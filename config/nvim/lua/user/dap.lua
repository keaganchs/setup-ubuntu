-- Python debugging. nvim-dap drives debugpy (installed by mason, user/lsp.lua);
-- nvim-dap-python supplies the launch configs and finds the project's
-- interpreter (.venv, $VIRTUAL_ENV or $CONDA_PREFIX); nvim-dap-view shows
-- variables, the stack and breakpoints while a session runs.
--
-- <leader>d keys rather than VS Code's F-keys: gnome-terminal keeps F10 (menu)
-- and F11 (fullscreen) for itself.
vim.pack.add({
    "https://github.com/mfussenegger/nvim-dap",
    "https://github.com/mfussenegger/nvim-dap-python",
    "https://github.com/igorlfs/nvim-dap-view",
})

local dap = require("dap")
require("dap-python").setup(vim.fn.stdpath("data") .. "/mason/packages/debugpy/venv/bin/python")
require("dap-view").setup({ auto_toggle = true })

vim.keymap.set("n", "<leader>db", dap.toggle_breakpoint, { desc = "Debug: toggle breakpoint" })
vim.keymap.set("n", "<leader>dc", dap.continue, { desc = "Debug: start / continue" })
vim.keymap.set("n", "<leader>dn", dap.step_over, { desc = "Debug: next line" })
vim.keymap.set("n", "<leader>di", dap.step_into, { desc = "Debug: step into" })
vim.keymap.set("n", "<leader>do", dap.step_out, { desc = "Debug: step out" })
vim.keymap.set("n", "<leader>dr", dap.run_to_cursor, { desc = "Debug: run to cursor" })
vim.keymap.set("n", "<leader>dq", dap.terminate, { desc = "Debug: stop" })
vim.keymap.set("n", "<leader>dt", require("dap-python").test_method, { desc = "Debug: test under cursor" })
vim.keymap.set("n", "<leader>dv", "<cmd>DapViewToggle<CR>", { desc = "Debug: toggle panels" })
