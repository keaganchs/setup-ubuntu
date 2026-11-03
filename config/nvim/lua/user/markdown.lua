-- markdown-preview.nvim: :MarkdownPreview renders the current buffer in the
-- browser and live-updates as you type. <leader>mp toggles it in a markdown
-- buffer.
--
-- The plugin ships without its preview server (app/bin); its app/install.sh
-- downloads a prebuilt one. That's checked on every start, not only when the
-- plugin is installed: the plugin's own installer runs in a terminal split
-- during startup, and once that was cut short the server was simply missing
-- and the preview did nothing. In the background, so startup doesn't wait; if
-- nvim quits first, the next start tries again. The marker is written only once
-- the download succeeds: install.sh unpacks straight into bin/, so a download
-- that's cut off leaves a broken server that still looks installed.
local function install_server(force)
    local app = vim.pack.get({ "markdown-preview.nvim" })[1].path .. "/app"
    local done = app .. "/bin/.installed"
    if not force and vim.uv.fs_stat(done) then
        return
    end
    local version = vim.json.decode(table.concat(vim.fn.readfile(app .. "/../package.json"))).version
    vim.notify("markdown-preview: downloading the preview server")
    vim.system({ "./install.sh", "v" .. version }, { cwd = app }, function(r)
        vim.schedule(function()
            if r.code == 0 then
                vim.fn.writefile({}, done)
                vim.notify("markdown-preview: preview server installed")
            else
                vim.notify("markdown-preview: server download failed; retrying next start", vim.log.levels.WARN)
            end
        end)
    end)
end

-- An update can move to a new server version, so fetch it again.
vim.api.nvim_create_autocmd("PackChanged", {
    callback = function(ev)
        if ev.data.spec.name == "markdown-preview.nvim" and ev.data.kind == "update" then
            install_server(true)
        end
    end,
})

vim.pack.add({ "https://github.com/iamcco/markdown-preview.nvim" })
install_server(false)

-- Only markdown, rather than the plugin's default of also claiming .mdx and
-- similar; and leave the preview tab open when switching away from the buffer.
vim.g.mkdp_filetypes = { "markdown" }
vim.g.mkdp_auto_close = 0

vim.api.nvim_create_autocmd("FileType", {
    pattern = "markdown",
    callback = function(ev)
        vim.keymap.set("n", "<leader>mp", "<cmd>MarkdownPreviewToggle<cr>",
            { buffer = ev.buf, desc = "Toggle markdown preview in the browser" })
    end,
})
