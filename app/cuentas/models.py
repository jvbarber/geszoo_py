"""
Usuarios, roles, permisos y ámbitos.

Dos ejes independientes:
  - ÁMBITO (AmbitoUsuario): QUÉ DATOS ve el usuario. Uno o varios nodos del organigrama
    (empresa, sede, división, departamento o equipo); ve lo que cuelga de ellos.
  - PERMISOS: QUÉ PUEDE HACER. Suma de los permisos de sus roles, más las excepciones
    individuales (conceder/denegar). Todo cambio queda en CambioPermiso.

Administrador global: sin empresa, sin restricciones. Administrador de empresa: todos los
permisos dentro de su empresa (incluido crear roles propios de la empresa).
"""
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.models import Marcas


class GestorUsuarios(BaseUserManager):
    use_in_migrations = True

    def _crear(self, email, password, **extra):
        if not email:
            raise ValueError("El correo es obligatorio")
        usuario = self.model(email=self.normalize_email(email).lower(), **extra)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._crear(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True, es_admin_global=True, empresa=None)
        return self._crear(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class Usuario(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(_("correo electrónico"), unique=True)
    nombre = models.CharField(_("nombre"), max_length=100)
    apellidos = models.CharField(_("apellidos"), max_length=150, blank=True)
    empresa = models.ForeignKey(
        "organizacion.Empresa", on_delete=models.PROTECT, null=True, blank=True,
        related_name="usuarios", verbose_name=_("empresa"),
    )
    es_admin_global = models.BooleanField(_("administrador global"), default=False)
    es_admin_empresa = models.BooleanField(_("administrador de la empresa"), default=False)
    is_active = models.BooleanField(_("activo"), default=True)
    is_staff = models.BooleanField(_("acceso a la administración técnica"), default=False)
    mfa_obligatorio = models.BooleanField(
        _("segundo factor obligatorio"), default=False,
        help_text=_("Solo el superadministrador puede activarlo o desactivarlo."),
    )
    idioma = models.CharField(_("idioma"), max_length=5, choices=[("es", "Castellano"), ("ca", "Valencià"),
                                                                  ("en", "English")], default="es")
    roles = models.ManyToManyField("Rol", through="AsignacionRol", through_fields=("usuario", "rol"),
                                   related_name="usuarios", blank=True)
    date_joined = models.DateTimeField(_("alta"), default=timezone.now)
    version = models.PositiveIntegerField(default=1, editable=False)

    objects = GestorUsuarios()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["nombre"]

    class Meta:
        verbose_name = _("usuario")
        verbose_name_plural = _("usuarios")
        ordering = ["nombre", "apellidos"]
        constraints = [
            # Todo usuario que no sea administrador global pertenece a una empresa.
            models.CheckConstraint(
                condition=models.Q(es_admin_global=True) | models.Q(empresa__isnull=False),
                name="usuario_con_empresa",
            ),
        ]

    def __str__(self):
        return self.nombre_mostrar

    @property
    def nombre_mostrar(self):
        return f"{self.nombre} {self.apellidos}".strip() or self.email

    def clean(self):
        super().clean()
        self.email = (self.email or "").strip().lower()
        if self.es_admin_global:
            self.empresa = None
            self.es_admin_empresa = False
        elif not self.empresa_id:
            raise ValidationError({"empresa": _("El usuario debe pertenecer a una empresa.")})

    # --- Permisos -------------------------------------------------------------
    @property
    def requiere_mfa(self):
        """Solo el superadministrador lo tiene siempre; al resto se lo activa él."""
        return bool(self.es_admin_global or self.mfa_obligatorio)

    def permisos_efectivos(self):
        """Conjunto de códigos «modulo.accion». Se cachea en el objeto (una petición)."""
        if not self.is_active:
            return frozenset()
        cache = getattr(self, "_permisos_cache", None)
        if cache is not None:
            return cache
        if self.es_admin_global or self.es_admin_empresa:
            codigos = set(Permiso.objects.filter(activo=True).values_list("codigo", flat=True))
        else:
            codigos = set(
                Permiso.objects.filter(activo=True, roles__asignaciones__usuario=self, roles__activo=True)
                .values_list("codigo", flat=True)
            )
            for codigo, tipo in self.excepciones.filter(permiso__activo=True).values_list("permiso__codigo", "tipo"):
                if tipo == ExcepcionPermiso.CONCEDER:
                    codigos.add(codigo)
                else:
                    codigos.discard(codigo)
        self._permisos_cache = frozenset(codigos)
        return self._permisos_cache

    def olvidar_permisos(self):
        self._permisos_cache = None
        self._ambitos_cache = None
        self._ancestros_cache = None

    def tiene(self, codigo):
        return codigo in self.permisos_efectivos()

    def puede(self, modulo, accion):
        return self.tiene(f"{modulo}.{accion}")


class Permiso(models.Model):
    codigo = models.CharField(max_length=60, unique=True)
    modulo = models.CharField(max_length=40)
    accion = models.CharField(max_length=20)
    descripcion = models.CharField(max_length=200)
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("permiso")
        verbose_name_plural = _("permisos")
        ordering = ["orden"]

    def __str__(self):
        return str(self.descripcion)


class Rol(Marcas):
    """Conjunto de permisos. Sin empresa: plantilla global (la define el admin global y
    pueden asignarla todas las empresas). Con empresa: rol propio de esa empresa."""

    empresa = models.ForeignKey(
        "organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True,
        related_name="roles", verbose_name=_("empresa"),
    )
    nombre = models.CharField(_("nombre"), max_length=100)
    descripcion = models.TextField(_("descripción"), blank=True)
    permisos = models.ManyToManyField(Permiso, related_name="roles", blank=True, verbose_name=_("permisos"))
    activo = models.BooleanField(_("activo"), default=True)
    version = models.PositiveIntegerField(default=1, editable=False)

    class Meta:
        verbose_name = _("rol")
        verbose_name_plural = _("roles")
        ordering = ["empresa__nombre", "nombre"]
        constraints = [
            models.UniqueConstraint(fields=["empresa", "nombre"], name="rol_nombre_unico_empresa"),
            models.UniqueConstraint(fields=["nombre"], condition=models.Q(empresa__isnull=True),
                                    name="rol_nombre_unico_global"),
        ]

    def __str__(self):
        return self.nombre if self.empresa_id else f"{self.nombre} (global)"

    @property
    def es_global(self):
        return self.empresa_id is None


class AsignacionRol(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="asignaciones")
    rol = models.ForeignKey(Rol, on_delete=models.CASCADE, related_name="asignaciones")
    asignado = models.DateTimeField(auto_now_add=True)
    asignado_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["usuario", "rol"], name="asignacion_rol_unica")]

    def clean(self):
        if self.rol.empresa_id and self.rol.empresa_id != self.usuario.empresa_id:
            raise ValidationError(_("El rol pertenece a otra empresa."))


class ExcepcionPermiso(models.Model):
    """Ajuste manual de un permiso para un usuario concreto, por encima de sus roles."""

    CONCEDER, DENEGAR = "conceder", "denegar"
    TIPOS = [(CONCEDER, _("Conceder")), (DENEGAR, _("Denegar"))]

    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="excepciones")
    permiso = models.ForeignKey(Permiso, on_delete=models.CASCADE, related_name="+")
    tipo = models.CharField(max_length=10, choices=TIPOS)
    motivo = models.CharField(_("motivo"), max_length=250, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = _("excepción de permiso")
        verbose_name_plural = _("excepciones de permisos")
        constraints = [models.UniqueConstraint(fields=["usuario", "permiso"], name="excepcion_unica")]


class AmbitoUsuario(models.Model):
    """Nodo del organigrama al que tiene acceso el usuario (puede tener varios)."""

    NIVELES = [
        ("empresa", _("Empresa")),
        ("sede", _("Sede")),
        ("division", _("División")),
        ("departamento", _("Departamento")),
        ("equipo", _("Equipo")),
    ]
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="ambitos")
    nivel = models.CharField(_("nivel"), max_length=15, choices=NIVELES)
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, related_name="+")
    sede = models.ForeignKey("organizacion.Sede", on_delete=models.CASCADE, null=True, blank=True, related_name="+")
    division = models.ForeignKey("organizacion.Division", on_delete=models.CASCADE, null=True, blank=True,
                                 related_name="+")
    departamento = models.ForeignKey("organizacion.Departamento", on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="+")
    equipo = models.ForeignKey("organizacion.Equipo", on_delete=models.CASCADE, null=True, blank=True,
                               related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("ámbito")
        verbose_name_plural = _("ámbitos")

    @property
    def nodo(self):
        return getattr(self, self.nivel)

    @property
    def nodo_id(self):
        return getattr(self, f"{self.nivel}_id")

    def clean(self):
        super().clean()
        orden = ["empresa", "sede", "division", "departamento", "equipo"]
        if self.nivel not in orden or not getattr(self, f"{self.nivel}_id", None):
            raise ValidationError({self.nivel or "nivel": _("Selecciona el elemento del nivel elegido.")})
        nodo = getattr(self, self.nivel)
        empresa_nodo = nodo.pk if self.nivel == "empresa" else nodo.empresa_id
        if self.usuario.empresa_id and empresa_nodo != self.usuario.empresa_id:
            raise ValidationError(_("El ámbito debe estar dentro de la empresa del usuario."))
        self.empresa_id = empresa_nodo
        # Solo queda informado el nivel elegido (más la empresa).
        for nivel in orden[1:]:
            if nivel != self.nivel:
                setattr(self, nivel, None)

    def __str__(self):
        return f"{self.get_nivel_display()}: {self.nodo}"


class CambioPermiso(models.Model):
    """Registro inmutable de cambios de roles, permisos, excepciones y ámbitos."""

    afectado = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rol = models.ForeignKey(Rol, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="+")
    accion = models.CharField(max_length=60)
    detalle = models.JSONField(default=dict)
    autor = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("El registro de cambios no se puede modificar.")
        super().save(*args, **kwargs)


class EventoAuditoria(models.Model):
    """Traza de auditoría: acciones de seguridad y de gestión, altas/cambios/borrados de
    datos (seguridad.auditoria_modelos) y exportaciones. Cada fila lleva la petición y la
    sesión en que ocurrió para reconstruir lo que hizo alguien en una sesión concreta."""

    usuario = models.ForeignKey(Usuario, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    empresa = models.ForeignKey("organizacion.Empresa", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="+")
    usuario_nombre = models.CharField(_("usuario"), max_length=150, blank=True)  # se conserva si se borra
    tipo = models.CharField(_("acción"), max_length=40, db_index=True)
    modelo = models.CharField(_("registro"), max_length=60, blank=True)
    objeto_id = models.CharField(_("id"), max_length=40, blank=True)
    resultado = models.CharField(_("resultado"), max_length=20, default="ok")
    detalle = models.JSONField(default=dict)
    ip = models.GenericIPAddressField(null=True, blank=True)
    request_id = models.CharField(_("petición"), max_length=32, blank=True)
    sesion_id = models.CharField(_("sesión"), max_length=32, blank=True)
    fecha = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = _("evento de auditoría")
        verbose_name_plural = _("auditoría")
        indexes = [models.Index(fields=["sesion_id"], name="auditoria_sesion"),
                   models.Index(fields=["request_id"], name="auditoria_peticion"),
                   models.Index(fields=["modelo", "objeto_id"], name="auditoria_objeto"),
                   models.Index(fields=["empresa", "-fecha"], name="auditoria_empresa")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("La auditoría no se puede modificar.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("La auditoría no se puede borrar.")
