# coding=utf-8
from __future__ import absolute_import

import octoprint.plugin
import octoprint.timelapse
from flask import make_response
from flask_babel import gettext
from octoprint.access.permissions import ADMIN_GROUP, USER_GROUP, Permissions
from octoprint.events import Events, eventManager
from octoprint.util import RepeatedTimer


class AutomaticshutdownPlugin(
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.SimpleApiPlugin,
    octoprint.plugin.EventHandlerPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.StartupPlugin,
):
    def __init__(self):
        self.abortTimeout = 0
        self.rememberCheckBox = False
        self.lastCheckBoxValue = False
        self._automatic_shutdown_enabled = False
        self._timeout_value = None
        self._abort_timer = None
        self._wait_for_timelapse_timer = None

    def initialize(self):
        self.abortTimeout = self._settings.get_int(["abortTimeout"])
        self._logger.debug("abortTimeout: %s" % self.abortTimeout)

        self.rememberCheckBox = self._settings.get_boolean(["rememberCheckBox"])
        self._logger.debug("rememberCheckBox: %s" % self.rememberCheckBox)

        self.lastCheckBoxValue = self._settings.get_boolean(["lastCheckBoxValue"])
        self._logger.debug("lastCheckBoxValue: %s" % self.lastCheckBoxValue)
        if self.rememberCheckBox:
            self._automatic_shutdown_enabled = self.lastCheckBoxValue

    def get_assets(self):
        return dict(js=["js/automaticshutdown.js"])

    def get_template_configs(self):
        return [
            dict(
                type="sidebar",
                name="Automatic Shutdown",
                custom_bindings=False,
                icon="power-off",
            ),
            dict(type="settings", custom_bindings=False),
        ]

    def is_template_autoescaped(self):
        return True

    def get_api_commands(self):
        return dict(enable=[], disable=[], abort=[])

    def is_api_protected(self):
        return True

    def on_api_command(self, command, data):
        required_permissions = {
            "enable": Permissions.PLUGIN_AUTOMATICSHUTDOWN_ENABLE,
            "disable": Permissions.PLUGIN_AUTOMATICSHUTDOWN_ENABLE,
            "abort": Permissions.PLUGIN_AUTOMATICSHUTDOWN_ABORT,
        }
        permission = required_permissions.get(command)
        if permission is None:
            return make_response("Unknown command", 400)
        if not permission.can():
            return make_response("Insufficient rights", 403)

        if command == "enable":
            self._automatic_shutdown_enabled = True
            self._logger.info("Automatic shutdown enabled")
        elif command == "disable":
            self._automatic_shutdown_enabled = False
            self._logger.info("Automatic shutdown disabled")
        elif command == "abort":
            if self._wait_for_timelapse_timer is not None:
                self._wait_for_timelapse_timer.cancel()
                self._wait_for_timelapse_timer = None
            if self._abort_timer is not None:
                self._abort_timer.cancel()
                self._abort_timer = None
            self._timeout_value = None
            self._logger.info("Shutdown aborted")

        if command == "enable" or command == "disable":
            self.lastCheckBoxValue = self._automatic_shutdown_enabled
            if self.rememberCheckBox:
                self._settings.set_boolean(
                    ["lastCheckBoxValue"], self.lastCheckBoxValue
                )
                self._settings.save()
                eventManager().fire(Events.SETTINGS_UPDATED)

        self._plugin_manager.send_plugin_message(
            self._identifier,
            dict(
                automaticShutdownEnabled=self._automatic_shutdown_enabled,
                type="timeout",
                timeout_value=self._timeout_value,
            ),
        )

    def on_event(self, event, payload):
        if event == Events.CLIENT_OPENED:
            self._plugin_manager.send_plugin_message(
                self._identifier,
                dict(
                    automaticShutdownEnabled=self._automatic_shutdown_enabled,
                    type="timeout",
                    timeout_value=self._timeout_value,
                ),
            )
            return

        if not self._automatic_shutdown_enabled:
            return

        if not self._settings.global_get(
            ["server", "commands", "systemShutdownCommand"]
        ):
            self._logger.warning(
                "systemShutdownCommand is not defined. Aborting shutdown..."
            )
            return

        if event not in [Events.PRINT_DONE, Events.PRINT_FAILED]:
            return

        if event == Events.PRINT_FAILED and not self._printer.is_closed_or_error():
            # Cancelled job
            return

        if event in [Events.PRINT_DONE, Events.PRINT_FAILED]:
            self._logger.info("Starting abort shutdown timer.")

            webcam_config = self._settings.global_get(
                ["webcam", "timelapse"], merged=True
            )
            timelapse_type = webcam_config["type"]
            if timelapse_type is not None and timelapse_type != "off":
                self._wait_for_timelapse_start()
            else:
                self._timer_start()
            return

    def _wait_for_timelapse_start(self):
        if self._wait_for_timelapse_timer is not None:
            return

        self._wait_for_timelapse_timer = RepeatedTimer(5, self._wait_for_timelapse)
        self._wait_for_timelapse_timer.start()

    def _wait_for_timelapse(self):
        c = len(octoprint.timelapse.get_unrendered_timelapses())

        if c > 0:
            self._logger.info(
                "Waiting for %s timelapse(s) to finish rendering before starting shutdown timer..."
                % c
            )
            self._plugin_manager.send_plugin_message(
                self._identifier,
                dict(
                    automaticShutdownEnabled=self._automatic_shutdown_enabled,
                    type="timelapse_processing",
                ),
            )
        else:
            self._timer_start()

    def _timer_start(self):
        if self._abort_timer is not None:
            return

        if self._wait_for_timelapse_timer is not None:
            self._wait_for_timelapse_timer.cancel()

        self._timeout_value = self.abortTimeout
        self._abort_timer = RepeatedTimer(1, self._timer_task)
        self._abort_timer.start()

    def _timer_task(self):
        if self._timeout_value is None:
            return

        self._timeout_value -= 1
        self._plugin_manager.send_plugin_message(
            self._identifier,
            dict(
                automaticShutdownEnabled=self._automatic_shutdown_enabled,
                type="timeout",
                timeout_value=self._timeout_value,
            ),
        )
        self._logger.info("Shutting down in {} seconds".format(self._timeout_value))
        if self._timeout_value <= 0:
            if self._wait_for_timelapse_timer is not None:
                self._wait_for_timelapse_timer.cancel()
                self._wait_for_timelapse_timer = None
            if self._abort_timer is not None:
                self._abort_timer.cancel()
                self._abort_timer = None
            self._shutdown_system()

    def _shutdown_system(self):
        shutdown_command = self._settings.global_get(
            ["server", "commands", "systemShutdownCommand"]
        )
        self._logger.info(
            "Shutting down system with command: {command}".format(
                command=shutdown_command
            )
        )
        try:
            import sarge

            p = sarge.run(shutdown_command, async_=True)
        except Exception as e:
            self._logger.exception("Error when shutting down: {error}".format(error=e))
            return

    def get_settings_defaults(self):
        return dict(abortTimeout=30, rememberCheckBox=False, lastCheckBoxValue=False)

    def on_settings_save(self, data):
        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)

        self.abortTimeout = self._settings.get_int(["abortTimeout"])
        self.rememberCheckBox = self._settings.get_boolean(["rememberCheckBox"])
        self.lastCheckBoxValue = self._settings.get_boolean(["lastCheckBoxValue"])

    def get_update_information(self):
        return dict(
            automaticshutdown=dict(
                displayName="Automatic Shutdown",
                displayVersion=self._plugin_version,
                # version check: github repository
                type="github_release",
                user="OctoPrint",
                repo="OctoPrint-AutomaticShutdown",
                current=self._plugin_version,
                # update method: pip w/ dependency links
                pip="https://github.com/OctoPrint/OctoPrint-AutomaticShutdown/archive/{target_version}.zip",
            )
        )

    def get_additional_permissions(self, *args, **kwargs):
        return [
            dict(
                key="ENABLE",
                name="Enable Automatic Shutdown",
                description=gettext("Allows to enable/disable Automatic Shutdown"),
                roles=["user"],
                dangerous=False,
                default_groups=[ADMIN_GROUP, USER_GROUP],
            ),
            dict(
                key="ABORT",
                name="Abort Automatic Shutdown",
                description=gettext("Allows to abort a pending Automatic Shutdown"),
                roles=["user"],
                dangerous=False,
                default_groups=[ADMIN_GROUP, USER_GROUP],
            ),
        ]

__plugin_name__ = "Automatic Shutdown"
__plugin_pythoncompat__ = ">=2.7,<4"


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = AutomaticshutdownPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.access.permissions": __plugin_implementation__.get_additional_permissions,
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information
    }
