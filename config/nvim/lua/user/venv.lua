-- <leader>v (or :VenvSelect) picks a Python venv or conda env in Telescope.
-- basedpyright and the debugger switch to it, terminals opened from nvim get it
-- activated, and the choice is remembered per project. Without a pick, the venv
-- active in the shell that started nvim is used, as before.
vim.pack.add({ "https://github.com/linux-cultist/venv-selector.nvim" })
require("venv-selector").setup({})
vim.keymap.set("n", "<leader>v", "<cmd>VenvSelect<CR>", { desc = "Pick a Python venv" })
