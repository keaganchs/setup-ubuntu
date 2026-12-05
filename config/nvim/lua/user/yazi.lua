-- yazi.nvim: open the yazi file manager (packages/yazi.sh) in a floating
-- window, on the current file. Files opened there come back into this nvim.
--
-- plenary, its one hard dependency, is already installed by user/telescope.lua,
-- which also gives yazi.nvim its directory search.
vim.pack.add({ "https://github.com/mikavilpas/yazi.nvim" })

-- yazi is the file browser: `nvim .` and `:e somedir` open it. netrw is off so
-- it doesn't take directories first.
vim.g.loaded_netrwPlugin = 1

-- Set up on VimEnter: for `nvim somedir`, setup opens yazi straight away, and
-- before VimEnter nvim's own startup then takes focus back from its window.
vim.api.nvim_create_autocmd("VimEnter", {
    once = true,
    callback = function()
        require("yazi").setup({
            open_for_directories = true,
            keymaps = { show_help = "<f1>" },
        })
    end,
})

vim.keymap.set({ "n", "v" }, "<leader>-", "<cmd>Yazi<cr>", { desc = "Open yazi at the current file" })
-- `-` again inside yazi goes up a directory (config/yazi/keymap.toml).
vim.keymap.set("n", "-", "<cmd>Yazi<cr>", { desc = "Open yazi at the current file" })
vim.keymap.set("n", "<leader>cw", "<cmd>Yazi cwd<cr>", { desc = "Open yazi in the working directory" })
vim.keymap.set("n", "<C-Up>", "<cmd>Yazi toggle<cr>", { desc = "Resume the last yazi session" })
