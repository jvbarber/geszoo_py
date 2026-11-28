from django.contrib.auth.backends import ModelBackend


class BackendEmail(ModelBackend):
    """Login por correo (sin distinguir mayúsculas)."""

    def authenticate(self, request, email=None, password=None, **kwargs):
        from .models import Usuario

        email = (email or kwargs.get("username") or "").strip().lower()
        if not email or password is None:
            return None
        try:
            usuario = Usuario.objects.select_related("empresa").get(email__iexact=email)
        except Usuario.DoesNotExist:
            Usuario().set_password(password)  # mismo coste: no revela si existe
            return None
        if usuario.check_password(password) and self.user_can_authenticate(usuario):
            return usuario
        return None
