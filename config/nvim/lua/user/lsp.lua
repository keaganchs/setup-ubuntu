vim.pack.add({
	{ src = "https://github.com/neovim/nvim-lspconfig" },
	{ src = "https://github.com/mason-org/mason.nvim" },
	{ src = "https://github.com/mason-org/mason-lspconfig.nvim" },
	{ src = "https://github.com/WhoIsSethDaniel/mason-tool-installer.nvim" },
})
require("mason").setup()
-- Python is basedpyright, not pyright: it also sends semantic tokens, so module
-- names like `torch` in `torch.tensor(...)` are coloured as modules, as in VS
-- Code, rather than as plain variables. pyright stays excluded in case an older
-- install of it is still around, which would otherwise run alongside.
require("mason-lspconfig").setup({ automatic_enable = { exclude = { "pyright" } } })
require("mason-tool-installer").setup({
	-- debugpy is for user/dap.lua, not an LSP server.
	ensure_installed = { "lua_ls", "basedpyright", "ruff", "typescript-language-server", "debugpy" },
})
-- basedpyright's own default is a stricter "recommended" mode; "standard" is
-- what pyright checks, so the diagnostics stay as they were. Ruff (its own LSP
-- server, enabled by mason-lspconfig) is the linter and sorts imports, so
-- basedpyright keeps only type checking.
vim.lsp.config("basedpyright", {
	settings = {
		basedpyright = {
			disableOrganizeImports = true,
			analysis = { typeCheckingMode = "standard" },
		},
	},
})

-- Errors show at the end of the line they're on; <leader>e opens the full
-- message, [d / ]d jump between them, <leader>sd lists the whole project's.
vim.diagnostic.config({ virtual_text = true, severity_sort = true, float = { source = true } })

vim.keymap.set("n", "gd", vim.lsp.buf.definition)
vim.keymap.set("n", "gr", vim.lsp.buf.references)
vim.keymap.set("n", "K", vim.lsp.buf.hover)
vim.keymap.set("n", "<leader>rn", vim.lsp.buf.rename)
vim.keymap.set("n", "<leader>e", vim.diagnostic.open_float)
vim.opt.completeopt = { "menu", "menuone", "noinsert" }
vim.api.nvim_create_autocmd("LspAttach", {
	callback = function(ev)
		local client = vim.lsp.get_client_by_id(ev.data.client_id)
		if client ~= nil and client:supports_method("textDocument/completion") then
			local triggers = client.server_capabilities.completionProvider.triggerCharacters or {}
			table.insert(triggers, "@")
			client.server_capabilities.completionProvider.triggerCharacters = triggers
			vim.lsp.completion.enable(true, client.id, ev.buf, { autotrigger = true })
			-- Tab / Shift-Tab move through the menu, Enter accepts (which also
			-- adds the import an item needs). Buffer-local so they win over
			-- UltiSnips' global <Tab>, which appears once a TeX file is opened.
			local function pum(menu_key, key)
				return function()
					return vim.fn.pumvisible() == 1 and menu_key or key
				end
			end
			vim.keymap.set("i", "<Tab>", pum("<C-n>", "<Tab>"), { expr = true, buffer = ev.buf })
			vim.keymap.set("i", "<S-Tab>", pum("<C-p>", "<S-Tab>"), { expr = true, buffer = ev.buf })
			vim.keymap.set("i", "<CR>", pum("<C-y>", "<CR>"), { expr = true, buffer = ev.buf })
		end
	end,
})
