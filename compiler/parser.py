"""Phase 2 - Syntax Analysis (PLY yacc, LALR(1)).
Validates CraftC grammar and builds an Abstract Syntax Tree of Node objects."""
import ply.yacc as yacc
from lexer import tokens, build_lexer, CraftError  # noqa: F401  (yacc needs `tokens`)


class Node:
    def __init__(self, kind, val=None, kids=(), line=0):
        self.kind, self.val, self.kids, self.line = kind, val, [k for k in kids if k is not None], line

    def dump(self, depth=0):
        v = '' if self.val is None else ' ' + (' '.join(map(str, self.val)) if isinstance(self.val, tuple) else str(self.val))
        ln = f'   [line {self.line}]' if self.line else ''
        return '\n'.join(['|  ' * depth + self.kind + v + ln] + [k.dump(depth + 1) for k in self.kids])


precedence = (('nonassoc', 'LT', 'GT', 'LE', 'GE', 'EQ', 'NE'),   # lowest
              ('left', 'PLUS', 'MINUS'),
              ('left', 'TIMES', 'DIVIDE'),
              ('right', 'UMINUS'))                                  # highest


def p_program(p):
    'program : top_list'
    p[0] = Node('Program', kids=p[1])


def p_list(p):
    '''top_list : top_list top
       stmts : stmts stmt
       members : members member
       fields : fields field'''
    p[0] = p[1] + [p[2]]


def p_list_empty(p):
    '''top_list :
       stmts :'''
    p[0] = []


def p_list_one(p):
    '''members : member
       fields : field'''
    p[0] = [p[1]]


def p_top(p):
    '''top : var_decl
           | func_decl
           | BLOCK ID LBRACE fields RBRACE SEMI
           | ENTITY ID LBRACE members RBRACE SEMI'''
    p[0] = p[1] if len(p) == 2 else Node(p[1].capitalize(), p[2], p[4], p.lineno(1))


def p_member(p):
    '''member : field
              | func_decl
       field : INT ID SEMI'''
    p[0] = p[1] if len(p) == 2 else Node('Field', p[2], line=p.lineno(1))


def p_func_decl(p):
    'func_decl : CRAFT ID LPAREN params RPAREN LBRACE stmts RBRACE'
    p[0] = Node('Func', p[2], [Node('Params', kids=p[4]), Node('Body', kids=p[7])], p.lineno(1))


def p_params(p):
    '''params : param_list
              |
       param_list : param_list COMMA INT ID
                  | INT ID'''
    if len(p) == 1: p[0] = []
    elif len(p) == 2: p[0] = p[1]
    elif len(p) == 3: p[0] = [Node('Param', p[2], line=p.lineno(1))]
    else: p[0] = p[1] + [Node('Param', p[4], line=p.lineno(3))]


def p_var_decl(p):
    '''var_decl : INT ID SEMI
                | INT ID ASSIGN expr SEMI
                | INT ID LBRACKET NUM RBRACKET SEMI
                | ID ID SEMI'''
    if p[1] != 'int': p[0] = Node('InstDecl', (p[1], p[2]), line=p.lineno(1))
    elif len(p) == 7: p[0] = Node('ArrayDecl', (p[2], p[4]), line=p.lineno(1))
    else: p[0] = Node('VarDecl', p[2], [p[4]] if len(p) == 6 else [], p.lineno(1))


def p_stmt_simple(p):
    '''stmt : var_decl
            | lvalue ASSIGN expr SEMI
            | DROP expr SEMI
            | SAY LPAREN expr RPAREN SEMI
            | call SEMI'''
    if len(p) == 2: p[0] = p[1]
    elif p[1] == 'drop': p[0] = Node('Drop', kids=[p[2]], line=p.lineno(1))
    elif p[1] == 'say': p[0] = Node('Say', kids=[p[3]], line=p.lineno(1))
    elif len(p) == 3: p[0] = Node('CallStmt', kids=[p[1]], line=p[1].line)
    else: p[0] = Node('Assign', kids=[p[1], p[3]], line=p[1].line)


def p_stmt_action(p):
    '''stmt : MOVE LPAREN expr RPAREN SEMI
            | HIT LPAREN expr RPAREN SEMI
            | ZOMBIEHIT LPAREN expr RPAREN SEMI
            | USESTAMINA LPAREN RPAREN SEMI
            | EAT LPAREN RPAREN SEMI'''
    tag = {'move': 'MOVE', 'hit': 'HIT', 'zombieHit': 'ZOMBIE_HIT', 'useStamina': 'STAMINA', 'eat': 'EAT'}[p[1]]
    p[0] = Node('Action', tag, [p[3]] if len(p) == 6 else [], p.lineno(1))


def p_stmt_if(p):
    '''stmt : IF LPAREN expr RPAREN LBRACE stmts RBRACE
            | IF LPAREN expr RPAREN LBRACE stmts RBRACE ELSE LBRACE stmts RBRACE'''
    kids = [p[3], Node('Then', kids=p[6])] + ([Node('Else', kids=p[10])] if len(p) == 12 else [])
    p[0] = Node('If', kids=kids, line=p.lineno(1))


def p_stmt_while(p):
    'stmt : WHILE LPAREN expr RPAREN LBRACE stmts RBRACE'
    p[0] = Node('While', kids=[p[3], Node('Body', kids=p[6])], line=p.lineno(1))


def p_lvalue(p):
    '''lvalue : ID
              | ID LBRACKET expr RBRACKET
              | ID DOT ID
       expr : ID
            | ID LBRACKET expr RBRACKET
            | ID DOT ID'''
    if len(p) == 2: p[0] = Node('Var', p[1], line=p.lineno(1))
    elif len(p) == 4: p[0] = Node('Member', (p[1], p[3]), line=p.lineno(1))
    else: p[0] = Node('Index', p[1], [p[3]], p.lineno(1))


def p_expr_binop(p):
    '''expr : expr PLUS expr
            | expr MINUS expr
            | expr TIMES expr
            | expr DIVIDE expr
            | expr LT expr
            | expr GT expr
            | expr LE expr
            | expr GE expr
            | expr EQ expr
            | expr NE expr'''
    p[0] = Node('BinOp', p[2], [p[1], p[3]], p[1].line)


def p_expr_other(p):
    '''expr : MINUS expr %prec UMINUS
            | LPAREN expr RPAREN
            | NUM
            | call'''
    if len(p) == 4: p[0] = p[2]
    elif len(p) == 3: p[0] = Node('Neg', kids=[p[2]], line=p.lineno(1))
    elif isinstance(p[1], Node): p[0] = p[1]
    else: p[0] = Node('Num', p[1], line=p.lineno(1))


def p_call(p):
    '''call : ID LPAREN args RPAREN
            | ID DOT ID LPAREN args RPAREN'''
    if len(p) == 5: p[0] = Node('Call', p[1], p[3], p.lineno(1))
    else: p[0] = Node('MethodCall', (p[1], p[3]), p[5], p.lineno(1))


def p_args(p):
    '''args : arg_list
            |
       arg_list : arg_list COMMA expr
                | expr'''
    if len(p) == 1: p[0] = []
    elif len(p) == 4: p[0] = p[1] + [p[3]]
    else: p[0] = p[1] if isinstance(p[1], list) else [p[1]]


def p_error(p):
    if p is None:
        raise CraftError('Syntax', 'Unexpected end of file (missing } or ;?)')
    raise CraftError('Syntax', f"Line {p.lineno}: syntax error at '{p.value}' ({p.type})")


class _Log:  # captures PLY grammar warnings so conflicts can be reported
    def __init__(self): self.msgs = []
    def warning(self, msg, *a): self.msgs.append(msg % a)
    error = critical = warning
    def info(self, *a): pass
    debug = info


_log = _Log()
_parser = yacc.yacc(debug=False, write_tables=False, errorlog=_log)
CONFLICTS = [m for m in _log.msgs if 'conflict' in m]


def parse(src):
    """Returns (AST root, printable AST)."""
    lexer = build_lexer()
    ast = _parser.parse(src, lexer=lexer)
    if lexer.errors:
        raise CraftError('Lexical', lexer.errors)
    return ast, ast.dump()
