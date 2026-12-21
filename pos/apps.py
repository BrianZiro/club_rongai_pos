from django.apps import AppConfig
class PosConfig(AppConfig):
    name = "pos"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from .security import client_ip

        def log(action):
            def handler(sender, request=None, user=None, credentials=None, **kwargs):
                from .services import audit
                name = user.get_username() if user else (credentials or {}).get("username", "")
                audit(user, action, str(name), client_ip(request))
            return handler

        for signal, action in ((user_logged_in, "login"), (user_logged_out, "logout"), (user_login_failed, "login_failed")):
            signal.connect(log(action), weak=False)
