from django import forms
from django.utils.translation import gettext_lazy as _


class LoginForm(forms.Form):
    email = forms.EmailField(label=_("Correo electrónico"),
                             widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label=_("Contraseña"), strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class CodigoMFAForm(forms.Form):
    codigo = forms.CharField(
        label=_("Código de 6 dígitos"), max_length=8, min_length=6,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric",
                                      "pattern": "[0-9]*", "autofocus": True,
                                      "class": "form-control form-control-lg gz-codigo"}),
    )

    def clean_codigo(self):
        return self.cleaned_data["codigo"].replace(" ", "")
