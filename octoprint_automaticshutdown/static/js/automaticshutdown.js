$(function() {
    function AutomaticShutdownViewModel(parameters) {
        var self = this;

        self.loginState = parameters[0];
        self.access = parameters[1];
        self.automaticShutdownEnabled = ko.observable();

        // Hack to remove automatically added Cancel button
        // See https://github.com/sciactive/pnotify/issues/141
        PNotify.prototype.options.confirm.buttons = [];
        self.timeoutPopupShutdownText = gettext('Shutting down in ');
        self.timeoutPopupTimelapseProcessingText = gettext('Waiting for timelapse to finish processing... ');
        self.abortShutdownButton = {
            text: 'Abort Shutdown',
            addClass: 'btn-block btn-danger',
            promptTrigger: true,
            click: function(notice, value){
                notice.remove();
                notice.get().trigger("pnotify.cancel", [notice, value]);
            }
        };
        self.timeoutPopupOptions = {
            title: gettext('System Shutdown'),
            title_escape: true,
            text_escape: true,
            type: 'notice',
            icon: true,
            hide: false,
            confirm: {
                confirm: true,
                buttons: []
            },
            buttons: {
                closer: false,
                sticker: false,
            },
            history: {
                history: false
            }
        };

        self.onAutomaticShutdownEvent = function() {
            if (self.automaticShutdownEnabled()) {
                $.ajax({
                    url: API_BASEURL + "plugin/automaticshutdown",
                    type: "POST",
                    dataType: "json",
                    data: JSON.stringify({
                        command: "enable"
                    }),
                    contentType: "application/json; charset=UTF-8"
                })
            } else {
                $.ajax({
                    url: API_BASEURL + "plugin/automaticshutdown",
                    type: "POST",
                    dataType: "json",
                    data: JSON.stringify({
                        command: "disable"
                    }),
                    contentType: "application/json; charset=UTF-8"
                })
            }
        }

        self.automaticShutdownEnabled.subscribe(self.onAutomaticShutdownEvent, self);

        self.showTimeoutPopup = function(text) {
            self.timeoutPopupOptions.text = text;
            self.timeoutPopupOptions.confirm.buttons =
                self.loginState.hasPermission(self.access.permissions.PLUGIN_AUTOMATICSHUTDOWN_ABORT)
                    ? [self.abortShutdownButton] : [];
            if (typeof self.timeoutPopup != "undefined") {
                self.timeoutPopup.update(self.timeoutPopupOptions);
            } else {
                self.timeoutPopup = new PNotify(self.timeoutPopupOptions);
                self.timeoutPopup.get().on('pnotify.cancel', function() {self.abortShutdown(true);});
            }
        };

        self.hideTimeoutPopup = function() {
            if (typeof self.timeoutPopup != "undefined") {
                self.timeoutPopup.remove();
                self.timeoutPopup = undefined;
            }
        };

        self.onDataUpdaterPluginMessage = function(plugin, data) {
            if (plugin != "automaticshutdown") {
                return;
            }

            self.automaticShutdownEnabled(data.automaticShutdownEnabled);

            if (data.type == "timeout") {
                if ((data.timeout_value != null) && (data.timeout_value > 0)) {
                    self.showTimeoutPopup(self.timeoutPopupShutdownText + data.timeout_value);
                } else {
                    self.hideTimeoutPopup();
                }
            } else if (data.type == "timelapse_processing") {
                self.showTimeoutPopup(self.timeoutPopupTimelapseProcessingText);
            }
        }

        self.abortShutdown = function(abortShutdownValue) {
            self.timeoutPopup.remove();
            self.timeoutPopup = undefined;
            $.ajax({
                url: API_BASEURL + "plugin/automaticshutdown",
                type: "POST",
                dataType: "json",
                data: JSON.stringify({
                    command: "abort"
                }),
                contentType: "application/json; charset=UTF-8"
            })
        }
    }

    OCTOPRINT_VIEWMODELS.push([
        AutomaticShutdownViewModel,
        ["loginStateViewModel", "accessViewModel"],
        document.getElementById("sidebar_plugin_automaticshutdown")
    ]);
});
