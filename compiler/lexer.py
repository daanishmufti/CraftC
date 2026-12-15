"""Phase 1 - Lexical Analysis (PLY lex).
Turns .craft source text into tokens, tracks line numbers, strips // comments,
and reports illegal characters."""
import re
import ply.lex as lex


class CraftError(Exception):
    """Raised by any phase; .phase says which one failed."""
    def __init__(self, phase, messages):
        self.phase, self.messages = phase, messages if isinstance(messages, list) else [messages]
        super().__init__('\n'.join(self.messages))


reserved = {w: w.upper() for w in ('int', 'craft', 'block', 'entity', 'if', 'else', 'while', 'drop',
                                   'say', 'move', 'hit', 'zombieHit', 'useStamina', 'eat')}

tokens = ['ID', 'NUM', 'PLUS', 'MINUS', 'TIMES', 'DIVIDE', 'LT', 'GT', 'LE', 'GE', 'EQ', 'NE',
          'ASSIGN', 'LPAREN', 'RPAREN', 'LBRACE', 'RBRACE', 'LBRACKET', 'RBRACKET',
          'SEMI', 'COMMA', 'DOT'] + list(reserved.values())

t_PLUS, t_MINUS, t_TIMES, t_DIVIDE = r'\+', r'-', r'\*', r'/'
t_LE, t_GE, t_EQ, t_NE, t_LT, t_GT, t_ASSIGN = r'<=', r'>=', r'==', r'!=', r'<', r'>', r'='
t_LPAREN, t_RPAREN, t_LBRACE, t_RBRACE = r'\(', r'\)', r'\{', r'\}'
t_LBRACKET, t_RBRACKET, t_SEMI, t_COMMA, t_DOT = r'\[', r'\]', r';', r',', r'\.'
t_ignore = ' \t\r'


def t_COMMENT(t):
    r'//[^\n]*'
    pass                                    # comments produce no token


def t_ID(t):
    r'[A-Za-z_][A-Za-z0-9_]*'
    t.type = reserved.get(t.value, 'ID')
    # '__' marks flattened fields (p__hp), tN are TAC temporaries, self is the hidden method pointer
    if t.type == 'ID' and ('__' in t.value or re.fullmatch(r't\d+|self', t.value)):
        t.lexer.errors.append(f"Line {t.lineno}: identifier '{t.value}' is reserved for the compiler")
    return t


def t_NUM(t):
    r'\d+'
    t.value = int(t.value)
    return t


def t_newline(t):
    r'\n+'
    t.lexer.lineno += len(t.value)


def t_error(t):
    t.lexer.errors.append(f"Line {t.lineno}: illegal character '{t.value[0]}'")
    t.lexer.skip(1)


def build_lexer():
    lexer = lex.lex(reflags=re.UNICODE)
    lexer.errors = []
    return lexer


def tokenize(src):
    """Returns (token list, printable token table). Raises CraftError on illegal input."""
    lexer = build_lexer()
    lexer.input(src)
    toks = list(iter(lexer.token, None))
    if lexer.errors:
        raise CraftError('Lexical', lexer.errors)
    rows = [f'{"LINE":<6}{"TOKEN":<12}LEXEME', '-' * 34]
    rows += [f'{t.lineno:<6}{t.type:<12}{t.value}' for t in toks]
    rows.append(f'\n{len(toks)} tokens')
    return toks, '\n'.join(rows)
