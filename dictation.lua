-- Parakeet dictation popup for Hammerspoon
-- Ctrl+Space: start / stop recording. Esc: cancel.
-- Live waveform while recording (self-disabling if canvas updates misbehave).
-- Requires the daemon from parakeet-dictation/ running (`./start.sh`).

local M = {}
local PORT = 8737
local MODE_NAME = "Default"
local PANEL_W, PANEL_H = 390, 90
local N_BARS = 80 -- thin bars; envelope interpolated from the 64 level samples

local canvas, timer, escTap
local smooth = {}          -- per-bar attack/decay smoothing
local wavesOK = true       -- waveform disabled if canvas updates ever throw
local waitingShown = false
local BAR_FIRST, STATUS_IDX = 2, 2 + N_BARS
local mutedByUs = nil      -- output device we muted for this recording (nil = none)

-- ---------------------------------------------------------------- output mute

-- Mute the default output while recording so music/system sounds don't leak
-- into the mic. Only mutes if the output isn't already muted, and remembers
-- the device so restoreOutput() unmutes exactly what we muted.
local function muteOutput()
  local dev = hs.audiodevice.defaultOutputDevice()
  if not dev or mutedByUs then return end
  if dev:muted() ~= false then return end -- already muted, or no mute control
  dev:setMuted(true)
  mutedByUs = dev
end

local function restoreOutput()
  if mutedByUs then
    mutedByUs:setMuted(false)
    mutedByUs = nil
  end
end

-- ---------------------------------------------------------------- helpers

local function api(method, path, cb)
  local url = "http://127.0.0.1:" .. PORT .. path
  local handler = function(status, body)
    if cb and status == 200 and body then
      cb(hs.json.decode(body))
    elseif cb then
      cb(nil)
    end
  end
  if method == "POST" then
    hs.http.asyncPost(url, "", nil, handler)
  else
    hs.http.asyncGet(url, nil, handler)
  end
end

local function hidePanel()
  if timer then timer:stop(); timer = nil end
  if canvas then canvas:hide(0.1); canvas = nil end
  restoreOutput()
  smooth = {}
  waitingShown = false
end

local function showResultAlert(msg, isError)
  hs.alert.show(msg,
    isError and { fillColor = { red = 0.55, green = 0.1, blue = 0.1, alpha = 0.85 } } or nil,
    1.2)
end

-- ---------------------------------------------------------------- typing

local function typeChunk(chunks, idx)
  idx = idx or 1
  if idx > #chunks then return end
  hs.eventtap.keyStrokes(chunks[idx])
  if idx < #chunks then
    hs.timer.doAfter(0.02, function() typeChunk(chunks, idx + 1) end)
  end
end

local function insertText(text)
  local chunks = {}
  for line in (text .. "\n"):gmatch("(.-)\n") do
    table.insert(chunks, line)
  end
  if #chunks == 0 then chunks = { text } end
  typeChunk(chunks)
end

-- ---------------------------------------------------------------- panel

local function buildPanel()
  local screen = hs.screen.primaryScreen():frame()
  local frame = {
    x = screen.x + (screen.w - PANEL_W) / 2,
    y = screen.y + 12,
    w = PANEL_W, h = PANEL_H,
  }
  local c = hs.canvas.new(frame)
  local gray = { red = 0.72, green = 0.72, blue = 0.75, alpha = 1 }

  -- layout derives from PANEL_H so resizing just works:
  local btnH = 20
  local bottomY = PANEL_H - btnH - 8           -- button/status row
  local waveCenter = bottomY - 22              -- vertical center of the wave zone

  local els = {
    { type = "rectangle", action = "fill",
      fillColor = { red = 0.12, green = 0.12, blue = 0.13, alpha = 0.97 },
      roundedRectRadii = { xRadius = 16, yRadius = 16 } },
  }
  -- waveform: many thin bars, centered on waveCenter, tiny "dot" minimum
  local barSpace = (PANEL_W - 32) / N_BARS
  for i = 1, N_BARS do
    els[#els + 1] = {
      type = "rectangle", action = "fill",
      fillColor = { red = 0.93, green = 0.93, blue = 0.95, alpha = 0.5 },
      frame = { x = 16 + (i - 1) * barSpace, y = waveCenter - 1, w = 2, h = 2 },
    }
  end
  els[#els + 1] = { type = "text", text = "🎙  " .. MODE_NAME,
    frame = { x = 16, y = bottomY + 1, w = 200, h = 18 }, textSize = 11,
    textColor = gray }

  els[#els + 1] = { id = "btnTranscribe", type = "rectangle", action = "fill",
    fillColor = { red = 0.22, green = 0.45, blue = 0.24, alpha = 1 },
    roundedRectRadii = { xRadius = 7, yRadius = 7 },
    trackMouseDown = true, trackMouseUp = true,
    frame = { x = PANEL_W - 234, y = bottomY, w = 108, h = btnH } }
  els[#els + 1] = { type = "text", text = "Transcribe",
    frame = { x = PANEL_W - 234, y = bottomY + 3, w = 108, h = 16 }, textSize = 11,
    textAlignment = "center",
    textColor = { red = 0.95, green = 0.95, blue = 0.95, alpha = 1 } }

  els[#els + 1] = { id = "btnCancel", type = "rectangle", action = "fill",
    fillColor = { red = 0.25, green = 0.25, blue = 0.27, alpha = 1 },
    roundedRectRadii = { xRadius = 7, yRadius = 7 },
    trackMouseDown = true, trackMouseUp = true,
    frame = { x = PANEL_W - 114, y = bottomY, w = 98, h = btnH } }
  els[#els + 1] = { type = "text", text = "Cancel  esc",
    frame = { x = PANEL_W - 114, y = bottomY + 3, w = 98, h = 16 }, textSize = 11,
    textAlignment = "center",
    textColor = gray }

  c:replaceElements(els)
  c:level(hs.canvas.windowLevels.floating)
  c:behaviorAsLabels({ hs.canvas.windowBehaviors.canJoinAllSpaces })
  -- (canvas, message, elementID, x, y)
  c:mouseCallback(function(_, msg, elId)
    if msg ~= "mouseUp" then return end
    if elId == "btnTranscribe" then
      M.stopDictation()
    elseif elId == "btnCancel" then
      api("POST", "/cancel")
      hidePanel()
    end
  end)
  return c
end

-- ---------------------------------------------------------------- waveform

local function updateWaveform(levels)
  if not (wavesOK and canvas) then return end
  local barSpace = (PANEL_W - 32) / N_BARS
  local ok, err = pcall(function()
    local n = #levels
    if n == 0 then return end
    for i = 1, N_BARS do
      -- spatial interpolation across level history -> smooth envelope
      local f = (i - 1) * (n - 1) / (N_BARS - 1)
      local l0 = math.floor(f) + 1
      local l1 = math.min(n, l0 + 1)
      local frac = f - (l0 - 1)
      local sampled = levels[l0] * (1 - frac) + levels[l1] * frac
      -- fast attack, slow decay: bars jump on sound and shrink gently
      local target = sampled * 70
      local prev = smooth[i] or 0
      local v = target > prev and (prev + (target - prev) * 0.6) or (prev * 0.85)
      smooth[i] = v
      local h = math.max(2, math.min(28, v))
      local alpha = 0.45 + math.min(0.5, v)
      local idx = BAR_FIRST - 1 + i
      canvas:elementAttribute(idx, "fillColor",
        { red = 0.93, green = 0.93, blue = 0.95, alpha = alpha })
      canvas:elementAttribute(idx, "frame",
        { x = 16 + (i - 1) * barSpace, y = (PANEL_H - 50) - h / 2, w = 2, h = h })
    end
  end)
  if not ok then
    wavesOK = false -- never let the waveform break dictation
    print("dictation: waveform disabled:", err)
  end
end

-- ---------------------------------------------------------------- poll

local function poll()
  api("GET", "/poll", function(res)
    if not res or not canvas then return end
    updateWaveform(res.levels or {})
    if res.phase == "transcribing" and not waitingShown then
      waitingShown = true
      pcall(function()
        canvas:elementAttribute(STATUS_IDX, "text", "🎙  " .. MODE_NAME .. " — transcribing…")
      end)
    end
    if res.phase == "idle" then
      hidePanel()
      if res.error and #res.error > 0 then
        showResultAlert("Dictation error: " .. res.error, true)
      elseif res.text and #res.text > 0 then
        hs.pasteboard.setContents(res.text) -- also land it on the clipboard
        insertText(res.text)
      end
    end
  end)
end

-- ---------------------------------------------------------------- actions

function M.startDictation(retry)
  api("POST", "/start", function(res)
    if not (res and res.ok) then
      if not retry then
        -- stale session on the daemon: clear it and try once more
        api("POST", "/cancel", function()
          hs.timer.doAfter(0.3, function() M.startDictation(true) end)
        end)
      else
        showResultAlert("Could not start (daemon busy or not running?)", true)
      end
      return
    end
    hidePanel()
    smooth = {}
    waitingShown = false
    muteOutput()
    canvas = buildPanel()
    canvas:show()
    if not escTap then
      escTap = hs.eventtap.new({ hs.eventtap.event.types.keyDown }, function(e)
        if canvas and canvas:isShowing() and e:getKeyCode() == hs.keycodes.map.escape then
          api("POST", "/cancel")
          hidePanel()
          return true -- swallow the esc
        end
        return false
      end)
      escTap:start()
    end
    timer = hs.timer.doEvery(0.05, poll)
  end)
end

function M.stopDictation()
  restoreOutput() -- sound comes back as soon as recording stops
  api("POST", "/stop")
end

-- Unmute if Hammerspoon reloads or quits mid-recording.
hs.shutdownCallback = restoreOutput

-- ---------------------------------------------------------------- hotkey

hs.hotkey.bind({ "ctrl" }, "space", function()
  if canvas and canvas:isShowing() then
    M.stopDictation()
  else
    M.startDictation()
  end
end)

return M
