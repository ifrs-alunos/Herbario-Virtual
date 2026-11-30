"""Leitura das fórmulas dos modelos matemáticos e das expressões dos requisitos.

As fórmulas são avaliadas com numexpr, cuja sintaxe é a das expressões do Python.
Aqui elas são analisadas sem ser executadas, para saber que nomes usam e validar
o cadastro antes de o modelo rodar com os dados das estações.
"""

import ast

# Funções que o numexpr aceita (numexpr.expressions.functions, versão 2.8)
FUNCTIONS = frozenset({
    'abs', 'arccos', 'arccosh', 'arcsin', 'arcsinh', 'arctan', 'arctan2', 'arctanh', 'ceil',
    'cos', 'cosh', 'exp', 'expm1', 'floor', 'fmod', 'log', 'log10', 'log1p', 'sin', 'sinh',
    'sqrt', 'tan', 'tanh', 'where',
})


class FormulaError(ValueError):
    """Fórmula com erro de sintaxe ou com função que o numexpr não conhece"""


def names_in(expression):
    """Nomes de variáveis e constantes usados na expressão (sem as funções).

    Levanta FormulaError se a expressão não for válida.
    """

    if not expression or not expression.strip():
        raise FormulaError("A fórmula está vazia.")

    try:
        arvore = ast.parse(expression.strip(), mode='eval')
    except SyntaxError as e:
        raise FormulaError("Erro de sintaxe na fórmula: {}".format(e.msg))

    nomes = set()
    funcoes = set()

    for no in ast.walk(arvore):
        if isinstance(no, ast.Call):
            if not isinstance(no.func, ast.Name):
                raise FormulaError("Chamada de função não permitida na fórmula.")
            funcoes.add(no.func.id)
        elif isinstance(no, ast.Attribute):
            raise FormulaError("A fórmula não pode usar atributos (\".\" depois de um nome).")
        elif isinstance(no, ast.Name):
            nomes.add(no.id)

    desconhecidas = funcoes - FUNCTIONS
    if desconhecidas:
        raise FormulaError("Função desconhecida na fórmula: {}. Disponíveis: {}.".format(
            ", ".join(sorted(desconhecidas)), ", ".join(sorted(FUNCTIONS))))

    return nomes - funcoes
