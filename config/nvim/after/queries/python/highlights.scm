;; extends

; nvim-treesitter tags the definitions of __init__ and __new__ as @constructor,
; which vscode.nvim colours like a class (green). VS Code colours them like any
; other method (yellow), so tag them as methods, above the default priority of
; 100 so this wins. Calls to a class, `Foo()`, stay @constructor and green, as
; they are in VS Code.
(function_definition
  name: (identifier) @function.method
  (#any-of? @function.method "__init__" "__new__")
  (#set! priority 101))
