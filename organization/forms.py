from django import forms

from operations.forms import StyledFormMixin

from .models import Company, Branch


class CompanyForm(StyledFormMixin, forms.ModelForm):
    """Edit the legal seller identity printed on commercial documents."""

    # The module's editing view requires an optimistic token on update.
    expected_version = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Company
        fields = [
            'name', 'registration_number', 'tin', 'email', 'phone',
            'website', 'address', 'logo', 'is_active',
        ]


class BranchForm(forms.ModelForm):
    """
    Form for creating and updating branch information.
    """
    
    class Meta:
        model = Branch
        fields = ['company', 'name', 'code', 'city', 'country', 'address', 'phone', 'email', 'is_active']
        widgets = {
            'company': forms.Select(attrs={
                'class': 'form-control',
                'required': True
            }),
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Branch name',
                'required': True
            }),
            'code': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Branch code (e.g., KLA, MBR)',
                'required': True
            }),
            'city': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'City',
                'required': True
            }),
            'country': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Country',
                'required': True
            }),
            'address': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Branch address',
                'rows': 3,
                'required': True
            }),
            'phone': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': '+256 700 123456',
                'required': True
            }),
            'email': forms.EmailInput(attrs={
                'class': 'form-control',
                'placeholder': 'branch@example.com',
                'required': True
            }),
            'is_active': forms.CheckboxInput(attrs={
                'class': 'form-check-input'
            }),
        }
