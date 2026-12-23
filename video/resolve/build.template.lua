-- OneKnock: build the launch film in DaVinci Resolve. Run it from Workspace > Scripts > OneKnock Build.
-- Written by video/make_resolve.py; edit the template, not this file.
local OUT, DIR, FPS = "--OUT--", "--DIR--", 60
local SCENES = {
--SCENES--
}
local log = io.open(DIR .. "/build.log", "w") or io.open(os.getenv("HOME") .. "/Movies/oneknock-build.log", "w") or io.open("/tmp/oneknock-build.log", "w")
local function say(...) local t = {} for i = 1, select("#", ...) do t[#t + 1] = tostring(select(i, ...)) end local s = table.concat(t, " ") if log then log:write(s .. "\n") log:flush() end print(s) end
local function fail(msg) say("FAILED: " .. msg) if log then log:close() end error(msg) end

local r = resolve or (Resolve and Resolve())
if not r then fail("no Resolve object: run this from Workspace > Scripts inside DaVinci Resolve") end
say(r:GetProductName(), r:GetVersionString())
local pm = r:GetProjectManager()
local name = "OneKnock Launch " .. os.date("%H%M%S")
local project = pm:CreateProject(name)
if not project then fail("could not create the project " .. name) end
say("project:", project:GetName())
say("set frame rate:", project:SetSetting("timelineFrameRate", tostring(FPS)), project:SetSetting("timelinePlaybackFrameRate", tostring(FPS)))
local pool = project:GetMediaPool()

local function exists(p) local f = io.open(p, "rb") if f then f:close() return true end return false end
local function import(path) local items = pool:ImportMedia({ path }) if not items or not items[1] then fail("could not import " .. path) end say("imported", path) return items[1] end

local function build(tag, video, w, h)
  project:SetSetting("timelineResolutionWidth", tostring(w)); project:SetSetting("timelineResolutionHeight", tostring(h))
  local pic, song = import(video), import(DIR .. "/song-60s.wav")
  -- find out whether endFrame counts the last frame or stops before it, so no cut drifts off its beat
  local probe = pool:CreateEmptyTimeline("probe " .. tag)
  local got = pool:AppendToTimeline({ { mediaPoolItem = pic, startFrame = 0, endFrame = 99, mediaType = 1 } })
  local dur = got and got[1] and got[1]:GetDuration() or 100
  local last = (dur == 100) and 1 or 0      -- 1: endFrame is the last frame shown
  say("probe duration for frames 0..99:", dur, "so endFrame is", last == 1 and "inclusive" or "exclusive")
  pool:DeleteTimelines({ probe })
  local tl = pool:CreateEmptyTimeline("OneKnock " .. tag)
  if not tl then fail("could not create the timeline") end
  project:SetCurrentTimeline(tl)
  tl:SetSetting("useCustomSettings", "1"); tl:SetSetting("timelineResolutionWidth", tostring(w)); tl:SetSetting("timelineResolutionHeight", tostring(h))
  local t0 = tl:GetStartFrame()
  local clips = {}
  for _, s in ipairs(SCENES) do clips[#clips + 1] = { mediaPoolItem = pic, startFrame = s.from, endFrame = s.to - last, mediaType = 1, trackIndex = 1, recordFrame = t0 + s.from } end
  local placed = pool:AppendToTimeline(clips)
  say("picture clips placed:", placed and #placed or 0, "of", #SCENES)
  local a = pool:AppendToTimeline({ { mediaPoolItem = song, startFrame = 0, endFrame = SCENES[#SCENES].to - last, mediaType = 2, trackIndex = 1, recordFrame = t0 } })
  say("song placed:", a and #a or 0)
  local total = 0
  for i, it in ipairs(tl:GetItemListInTrack("video", 1) or {}) do total = total + it:GetDuration(); say(string.format("  clip %2d  starts %5d  lasts %4d  (%s)", i, it:GetStart() - t0, it:GetDuration(), SCENES[i] and SCENES[i].name or "?")) end
  say("timeline length in frames:", total, "expected", SCENES[#SCENES].to)
  local colors = { "Red", "Yellow", "Green", "Cyan", "Blue", "Purple", "Pink" }
  for i, s in ipairs(SCENES) do tl:AddMarker(s.from, colors[(i - 1) % #colors + 1], s.name, "cut on the beat", 1) end
  -- deliver
  project:SetCurrentRenderFormatAndCodec("mp4", "H264")
  local ok = project:SetRenderSettings({ SelectAllFrames = true, TargetDir = OUT, CustomName = "oneknock-resolve-" .. tag, FormatWidth = w, FormatHeight = h, FrameRate = FPS, ExportVideo = true, ExportAudio = true, VideoQuality = "Best" })
  local job = project:AddRenderJob()
  say("render settings:", ok, "job:", job)
  return job
end

local jobs = { build("wide", OUT .. "/launch-master.mp4", 1920, 1080) }
if exists(OUT .. "/launch-master-vertical.mp4") then jobs[#jobs + 1] = build("vertical", OUT .. "/launch-master-vertical.mp4", 1080, 1920) else say("no vertical master yet: wide only") end
pm:SaveProject()
say("start rendering:", project:StartRendering())
say("DONE: Resolve is rendering into " .. OUT)
if log then log:close() end
