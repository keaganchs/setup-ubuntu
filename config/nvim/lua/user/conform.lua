vim.pack.add({ "https://github.com/stevearc/conform.nvim" })
require("conform").setup({
    formatters_by_ft = {
        -- Ruff in place of isort + black. Not ruff_fix: it would delete an import
        -- on save before the code using it is written.
        python = { "ruff_organize_imports", "ruff_format" },
    },
    format_on_save = {
        timeout_ms = 1000,
        lsp_fallback = true,
    },
})
