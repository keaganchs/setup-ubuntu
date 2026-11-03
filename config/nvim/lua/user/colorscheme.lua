-- VS Code's default dark theme (Dark Modern), on a near-black violet background.
--
-- vscode.nvim carries VS Code's own syntax palette -- #569CD6 keywords,
-- #CE9178 strings, #4EC9B0 types, #DCDCAA functions, #6A9955 comments -- and
-- maps it onto treesitter captures and LSP semantic tokens, so the per-language
-- highlighting lands where VS Code puts it rather than where a generic vim
-- syntax file would.
vim.pack.add({ "https://github.com/Mofiqul/vscode.nvim" })

-- The editor background is #131215, a near-black with a faint violet tint
-- (hue 260, saturation 8%). Every chrome colour below takes that hue and
-- saturation and sits the same lightness step above it as VS Code's matching
-- neutral grey does above its editor background, so tabs, floats and the
-- cursorline stand apart from the editor the way they do in VS Code. The
-- syntax colours keep their contrast: #D4D4D4 text is 12.6:1, #6A9955 comments
-- 5.6:1.
--
-- Greys that carry *text* (line numbers, inactive splits, the cursor, ghost
-- text) are deliberately not in this table: VS Code leaves them neutral.
local background = {
    vscBack = "#131215", -- editor background
    vscTabCurrent = "#131215",
    vscTabOther = "#211F24",
    vscTabOutside = "#19181C",
    vscLeftDark = "#19181C", -- sidebars, and telescope/oil panes
    vscLeftMid = "#2A282F", -- status line
    vscPopupBack = "#141316", -- floats: hover, diagnostics, completion
    vscPopupHighlightGray = "#2E2B33", -- selected completion item
    vscCursorDarkDark = "#161518", -- cursorline
    vscSplitDark = "#37343D", -- window separators
    vscSplitThumb = "#35323B",
    vscContext = "#333039", -- indent guides
    vscFoldBackground = "#201E24",
}

require("vscode").setup({
    style = "dark",
    color_overrides = background,
})

vim.o.background = "dark"
vim.cmd.colorscheme("vscode")
