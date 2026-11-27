# Coloque este arquivo em: sua_app/templatetags/app_extras.py
# (crie também um sua_app/templatetags/__init__.py vazio, se ainda não existir)
#
# Necessário porque o Django template não permite `dicionario[variavel]`
# diretamente (só `dicionario.chave_fixa`). Usado em teacher/grades.html
# como {{ student.grades|get_item:assessment.id }}.

from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    if not dictionary:
        return None
    return dictionary.get(key)
