-- Yazi's stock position block repeats sep_right.open as the join after the
-- percent block, which would draw a second rounded cap mid-bar. tmux's bar
-- rounds only the leftmost cap, so this is the stock function minus that join.
function Status:position()
	local cursor = self._current.cursor
	local length = #self._current.files
	return ui.Span(string.format(" %2d/%-2d ", math.min(cursor + 1, length), length)):style(self:style().main)
end
