# iTerm2 capabilities, 3 December 2026

I gathered these notes by web research on 3 December 2026 for the bcome full-screen interface report. Check the sources before building on any point.

Abbreviations: RN means the iTerm2 changelogs on the downloads page, https://iterm2.com/downloads.html. Each changelog sits under its own version there. ESC = escape codes reference, https://iterm2.com/documentation-escape-codes.html. SRC means the iTerm2 source mirror, https://github.com/gnachman/iTerm2. The canonical repository is https://gitlab.com/gnachman/iterm2.

## Current version

- The latest stable release is 3.7.9, built 20 November 2026. It is a security release. Source: RN.
- 3.7.0 shipped on 8 September 2026. 3.6.0 shipped on 16 September 2025, and 3.5.0 in May 2024. Sources: RN; https://iterm2.com/news.html.
- 3.7.10 is in beta (3.7.10beta2). Source: RN.
- 3.7.9 fixed a flaw in which a crafted file shown with `cat` could run commands. The attack went through the Kitty image and drag-and-drop replies. Replies to programs no longer carry control characters. Source: RN (3.7.9).
- One iTerm2 3.7.9 session was observed locally on this date with `LC_TERMINAL_VERSION=3.7.9`, `COLORTERM=truecolor`, `TERM=xterm-256color` and `TERM_FEATURES=T3LrMSc7UUw9Ts3BFGsSyHNoSxFP`. The environment passed through another program first, so some variables may have been stripped. Source: local observation, decoded with https://iterm2.com/feature-reporting/.

## 1. Graphics

- **Inline images protocol (OSC 1337 File=).** The form is `ESC ] 1337 ; File=[args]:<base64> BEL`. Arguments are `name`, `size`, `width`, `height` and `preserveAspectRatio`, plus `inline=1` to display rather than download. Width and height take cells (`N`), pixels (`Npx`), percent (`N%`) or `auto`. Source: https://iterm2.com/documentation-images.html.
- Animated GIFs have worked since 2.9.20150512. Since 3.2.0, images render at the correct size on Retina displays. Source: https://iterm2.com/documentation-images.html.
- Inline SVG arrived in 3.5.0. Inline HEIC arrived in 3.6.x. Source: RN (3.5.0, 3.6.1/3.6.2).
- Multipart transfer arrived in 3.5: `MultipartFile=`, then `FilePart=` chunks, then `FileEnd`. It is needed in tmux integration. iTerm2 caps any one sequence at 1,048,576 bytes. Source: https://iterm2.com/documentation-images.html.
- Inline images are placed at the cursor and scroll with the text. The protocol has no image IDs and no way to delete or replace an image in place. To redraw, you overwrite its cells. Source: inferred from the absence of such arguments in https://iterm2.com/documentation-images.html.
- **Kitty graphics protocol.** It was first added in the 3.5.4beta2 beta (September 2024), "except animation". It ships in the 3.6 stable line, which added file and shared-memory sources in 3.6.1/3.6.2. Sources: RN (3.5.4beta2, 3.6.1, 3.6.2). The exact first stable version is unconfirmed: the 3.5.x stable notes do not mention it.
- Kitty graphics is still being fixed in every 3.7.x release:
  - Placeholder cells that showed a cropped image (3.7.7).
  - Placeholders without the optional high-byte diacritic (3.7.3).
  - A stale image when an ID was reused (3.7.5).
  - The image cache evicting the wrong image (3.7.8).
  - Unbounded memory use with programs that "animate" by redrawing frames (3.7.3).

  Source: RN.
- **Unicode placeholders** (U+10EEEE, virtual placements with `U=1`) work in 3.7.x stable. See the 3.7.3 and 3.7.7 fixes above. Sources: RN; spec at https://sw.kovidgoyal.net/kitty/graphics-protocol/.
- **z-index and deletion.** The parser reads the `z` key. Deletion has its own test suite. Source: SRC `sources/InlineImages/KittyImageCommand.swift`, `ModernTests/KittyDeletionTests.swift`. Whether z-index layering matches kitty in every case is unconfirmed.
- **Kitty animation (`a=f`, `a=a`, `a=c`) is not supported.** The source says "iTerm2 has no animation" and refuses `a=f` with `EINVAL:Animation is not supported`. Note dated 2 December 2026. Source: SRC `docs/swift-migration/bugs/2-wrong-behavior-kitty-graphics-animation-frames-sent-in-chunks-are-refused-differently-from-kitty.md`.
- **Detecting Kitty graphics support.** Send `a=q` followed by DA1 (`ESC [ c`). A graphics reply before the DA1 reply means support. A feature query (`e=`) reports which keys are supported. iTerm2 has tests for feature queries (`ModernTests/KittyFeatureQueryTests.swift`). Sources: https://sw.kovidgoyal.net/kitty/graphics-protocol/; SRC.
- **Sixel** is supported. Since 3.3.0, DA1 reports Sixel. 3.6.x fixed "many bugs in SIXEL image decoding". `Sx` appears in `TERM_FEATURES`. Sources: RN (3.3.0, 3.6.1); https://iterm2.com/feature-reporting/.
- **Redraw performance.** iTerm2 publishes no figures for redrawing images many times a second. This is unconfirmed. The memory-growth and cache fixes above suggest frequent image redraws are a lightly used path. Source: RN.
- **Which one for a live UI.** Kitty graphics with image IDs, or with Unicode placeholders, is the only iTerm2 protocol that can replace or delete an image without repainting cells. It is also the newest and most-patched path. Inline images (OSC 1337) are the most mature. This is a judgement from the sources above, not a vendor statement.

## 2. Mouse

- iTerm2 supports mouse modes 1000, 1002, 1003 (any-event, so hover) and 1006 (SGR). It advertises them as `M` in `TERM_FEATURES`. Source: https://iterm2.com/feature-reporting/.
- 3.5.0 added SGR-Pixels (DECSET 1016) for pixel-precise mouse reports. The same release added horizontal scrolling and mouse buttons 10 and 11. Source: RN (3.5.0).
- 3.5.0 added pointer shapes (OSC 22), using X cursor names such as `hand2`, `xterm`, `crosshair` and `sb_h_double_arrow`. Before 3.7.0, iTerm2 ignored OSC 22 while mouse reporting was on. A 3.7.0 beta fixed this and added `fleur`, `watch`, `plus` and `minus`. Source: RN (3.5.0, 3.7.0beta8).
- Users can turn off mouse reporting in their profile, or limit it to the alternate screen. Holding Option bypasses it for the moment, for example to select text. Source: https://iterm2.com/documentation-preferences-profiles-terminal.html.
- 3.7.0 added the Kitty drag-and-drop protocol (OSC 72). A TUI with mouse reporting on can accept dropped files, text and images, and can offer data to drag out. Source: RN (3.7.0).

## 3. Keyboard

- The Kitty keyboard protocol has been supported since the 3.5.x betas (3.5.4beta2). 3.5.x stable fixed bugs in it (3.5.12), and it is still being fixed in 3.7.x. Sources: RN (3.5.4beta2, 3.5.12, 3.7.1, 3.7.5, 3.7.7, 3.7.8).
- Since 3.7.8, the main and alternate screens keep separate keyboard modes, so a TUI that exits uncleanly no longer leaves the shell in Kitty mode. Source: RN (3.7.8).
- iTerm2's docs call the older profile option "Report modifiers using CSI u" "not recommended" and tell programs to use the Kitty protocol instead. The "Apps can change how keys are reported" setting lets programs switch modes. Source: https://iterm2.com/documentation-preferences-profiles-keys.html.
- Left and right Control, Command and fn can be reported, but only to programs using the Kitty protocol. Source: https://iterm2.com/documentation-preferences-profiles-keys.html.
- **Option key.** Each Option key can be set to "Esc+" (recommended) or "Meta". Meta sets the high bit "and is not compatible with modern systems". Users choose this per profile, so a TUI cannot assume Option sends Alt. Source: https://iterm2.com/documentation-preferences-profiles-keys.html.
- Before 3.7.5, CSI u mode with Option set to Meta sent nothing for Option+letter. Source: RN (3.7.5).
- modifyOtherKeys is supported, including its state restore in tmux. Source: RN (3.5.0, 3.7.0).
- Detecting Kitty keyboard support: send `CSI ? u`, then DA1. Support is unconfirmed from iTerm2's own docs, but the protocol spec defines it. Source: https://sw.kovidgoyal.net/kitty/keyboard-protocol/.

## 4. Rendering

- **True colour** is supported. `COLORTERM=truecolor` is set, and `T3` in `TERM_FEATURES` means both semicolon and colon RGB forms. Sources: https://iterm2.com/feature-reporting/; local observation.
- **Synchronized output** (DECSET 2026) arrived in 3.5.0 and is advertised as `Sy`. A bug in which part of the screen stopped updating under synchronized updates was fixed in 3.7.8. Sources: RN (3.5.0, 3.7.8); https://iterm2.com/feature-reporting/.
- **DECRQM** has been supported since 3.3.0. Whether it answers for mode 2026 specifically is unconfirmed. Source: RN (3.3.0).
- **Focus reporting** (1004) is supported and advertised as `F`. Since 3.7.0, tmux panes receive focus reports only if their program asked for them. Source: RN (3.7.0).
- **Bracketed paste** (2004) is supported and advertised as `B`. Users can forbid it. Sources: https://iterm2.com/documentation-preferences-profiles-terminal.html; https://iterm2.com/feature-reporting/.
- **OSC 10/11 colour queries** are supported and were added in an early 3.x release. The exact version is unconfirmed. iTerm2 also answers `OSC 4 ; -1 ; ?` and `OSC 4 ; -2 ; ?`. Sources: RN; ESC.
- **Dark-mode reporting.** 3.6.6 added DECSET 2031 and DSR 996/997, so a program can ask whether the theme is light or dark and be told when it changes. Source: RN (3.6.6).
- **Dual-mode colours** are iTerm2-only. One SGR sequence carries both a light-theme and a dark-theme colour: `CSI 38:12:…m` or `CSI 38:13:…m`, with 48 for background and 58 for underline. Source: ESC; RN (3.7.0).
- **Underlines.** Coloured underlines (SGR 58) and double underline (SGR 21) arrived in 3.5.0. Curly underline is `CSI 4:3 m`. Strikethrough and overline are advertised as `Gs`, though `Go` was absent from the observed string. Sources: RN (3.5.0); ESC.
- **Unicode widths.** The profile setting "Use Unicode Version 9+ Widths" is on by default (`UnicodeVersion` default 9). The setting "Ambiguous characters are double-width" is off unless the user turns it on. Programs can switch with `OSC 1337 ; UnicodeVersion=`. Sources: https://iterm2.com/documentation-preferences-profiles-text.html; ESC.
- **Emoji.** 3.5.0 added Unicode 15 emoji and double-width flags. It supports variation selector 16 (VS16) "except in alternate screen mode". So emoji that need VS16 may be one cell wide in a full-screen UI. This pitfall is still present as far as the changelog shows. Source: RN (3.5.0).
- **Nerd Fonts.** Nerd Font glyphs render, and there is a "Nerd Font Bundle" option. 3.7.0 made them render in tab and pane titles. Source: RN (3.7.0).
- **Ligatures.** The profile docs say enabling ligatures "disables the GPU renderer". The 3.7.x changelog, however, fixes bugs that occur "with ligatures on and GPU rendering", so the docs may be stale. This is unconfirmed. Sources: https://iterm2.com/documentation-preferences-profiles-text.html; RN (3.7.8).
- **Box drawing.** iTerm2 draws box-drawing and Powerline glyphs itself. Fixes have continued, for example dashed box lines under ligatures in 3.7.0. Source: RN.
- **GPU renderer and frame rate.** The Metal renderer is optional and can switch off on battery. "Maximize throughput" lowers the frame rate during heavy output, and "You probably need to disable this to hit 120 FPS". Source: https://iterm2.com/documentation-preferences-general.html.
- 3.7.0 caps frame rate at 30 fps in low-power mode. The same release made the non-GPU renderer redraw only changed lines. Source: RN (3.7.0).
- **Double-width and double-height lines** (DECDWL and DECDHL, `ESC # 3/4/6`) arrived in 3.7.0. Source: RN (3.7.0); ESC.

## 5. Hyperlinks

- OSC 8 is supported. The only parameter is `id`. Since 3.4, `file://` URLs may carry `#line:col`. Source: ESC.
- Cmd-click opens a link or file, through Semantic History for paths. Since 3.6.7, Cmd-Shift-click opens an OSC 8 URL in a split pane, and `target=` reuses the in-app browser. Sources: https://iterm2.com/documentation-preferences-profiles-advanced.html; RN (3.6.7).
- A plain click on a link does nothing special. With mouse reporting on, it goes to the program. This is unconfirmed: it is inferred from the docs, which name only Cmd-click.

## 6. iTerm2-specific features

- **Notifications.**
  - `OSC 9 ; message ST` is supported and advertised as `No`. Source: ESC.
  - 3.5.0 added a richer `OSC 1337 ; Notification=message=…;title=…;subtitle=…;image=… BEL`. Source: RN (3.5.0).
  - OSC 777 does not appear in the escape codes page or the changelogs. Treat it as unsupported (unconfirmed).
- **Progress bar in the tab** (OSC 9;4) arrived in 3.6.6. Its states are 0 clear, 1 normal, 2 error, 3 indeterminate and 4 paused. It is advertised as `P` since 3.6.7. Source: RN (3.6.6, 3.6.7); ESC.
- **Session status** (`OSC 21337 ; indicator=#rrggbb ; status=text ; status-color=#rrggbb ST`) arrived in 3.7.0. It sets the tab's dot and subtitle. Source: RN (3.7.0); ESC.
- **Tab colour** uses `OSC 6 ; 1 ; bg ; red|green|blue ; brightness ; N ST` or `OSC 1337 ; SetColors=tab=RRGGBB`. Source: ESC.
- **Badge** uses `OSC 1337 ; SetBadgeFormat=<base64> ST`. Source: https://iterm2.com/documentation-badges.html.
- **Marks and attention.** `OSC 1337 ; SetMark`, `RequestAttention=yes|once|fireworks` and `StealFocus` are available. Source: ESC.
- **User variables.** `OSC 1337 ; SetUserVar=key=<base64>` sets `user.key`. Titles, badges and status-bar components can show it, and Python scripts can read it. Sources: ESC; https://iterm2.com/documentation-variables.html.
- **Status bar.** Components can show interpolated strings or call Python API functions. Source: https://iterm2.com/documentation-status-bar.html.
- **Python API.** A user-installed script can drive iTerm2 for layouts, sessions, custom components and more. It runs in iTerm2's own runtime, not in the program inside the terminal. Source: https://iterm2.com/python-api/.
- **In-terminal buttons.** `OSC 1337 ; Button=type=custom;code=N;icon=<SF Symbol>` draws a clickable button that sends `CSI ? 1337 ; N ~`. The docs say 3.6.9+, but the changelog lists it under 3.7.0. Source: ESC; RN.
- **Blocks.** `OSC 1337 ; Block=id=…;attr=start|end`, plus `UpdateBlock` for fold and unfold (3.6.9+). Source: ESC.
- **Other.** Copy mode is a keyboard selection mode, with copy-mode actions bindable since 3.6.0. Semantic History lets Cmd-click open files. Shell integration uses OSC 133 A–D and OSC 1337 CurrentDir/RemoteHost. `Copy=` and OSC 52 write to the clipboard; OSC 52 needs user consent, and `Cw` was absent from the observed string. Sources: https://iterm2.com/documentation-copymode.html; https://iterm2.com/documentation-shell-integration.html; ESC; RN (3.5.0, 3.6.0).
- **Cell size.** `OSC 1337 ; ReportCellSize` returns cell height, width and scale, which is useful for sizing images. Source: ESC.

## 7. Known pitfalls

- **tmux integration (tmux -CC).** Single large OSC 1337 File sequences can exceed tmux's limits, so you must use the multipart form. Source: https://iterm2.com/documentation-images.html.
- Kitty graphics through tmux needs Unicode placeholders, because tmux moves text, not images. Source: https://sw.kovidgoyal.net/kitty/graphics-protocol/.
- iTerm2's tmux integration page lists no image or passthrough limits. Behaviour there is unconfirmed. Source: https://iterm2.com/documentation-tmux-integration.html.
- **Plain tmux.** Passthrough of images needs tmux's `allow-passthrough` option and DCS wrapping. Unconfirmed from iTerm2 sources; see tmux's manual, https://man.openbsd.org/tmux.
- tmux also strips or rewrites modes such as 2026, the Kitty keyboard protocol and OSC 22. This is unconfirmed per mode.
- iTerm2 has had several tmux fixes: passthrough limits (3.5.x), alternate screen in -CC (3.7.0) and focus-report leaks (3.7.0). Source: RN.
- **Option key.** Configuration varies from user to user. See section 3.
- **VS16 in the alternate screen.** See section 4.
- **Kitty animation** is refused with an error. Kitty graphics placeholders and caching were still being fixed in November 2026. Source: SRC; RN.
- **Performance.** The frame rate drops under heavy output when "Maximize throughput" is on. It is capped at 30 fps in low-power mode, and the GPU renderer may be off on battery. Ligatures may force the slower renderer (see section 4). Sources: https://iterm2.com/documentation-preferences-general.html; RN (3.7.0).
- **Differences from kitty, Ghostty and WezTerm.**
  - iTerm2 alone has OSC 1337 images, dual-mode colours, OSC 21337, Buttons and badges.
  - It lacks Kitty animation.
  - Its Option key handling is set by the user.
  - `TERM` stays `xterm-256color`; there is no iTerm2 terminfo name.

  Sources: ESC; local observation.
- **Security.** Since 3.7.9, replies are stripped of control characters. Do not rely on replies containing anything unusual. Source: RN (3.7.9).

## 8. Detecting capabilities

- **`TERM_FEATURES` and `OSC 1337 ; Capabilities ST`.** These are iTerm2's own feature-report spec. The env var is set; the query replies `OSC 1337 ; Capabilities=<string> ST`. Codes include `T` (true colour), `M` (mouse), `Sy` (sync), `H` (OSC 8), `No` (OSC 9), `Sx` (sixel), `F` (file images, or focus: the code is ambiguous), `P` (progress) and `Uw` (Unicode version). Kitty graphics and Kitty keyboard have no codes. Source: https://iterm2.com/feature-reporting/.
- **XTVERSION** (`CSI > q`) replies `DCS > | iTerm2 <version> ST`. Source: ESC.
- **DA1** (`CSI c`) reports a VT200-class terminal with Sixel. Since 3.5.0, DA2 reports xterm version 314 and vt220. Source: RN (3.3.0, 3.5.0).
- **DECRQM** (`CSI ? Pm $ p`) has been supported since 3.3.0. Source: RN (3.3.0).
- **Environment.**
  - `TERM_PROGRAM=iTerm.app` is the widely used check. It was not seen in the local observation, so it was perhaps stripped. Source: https://groups.google.com/g/iterm2-discuss/c/MpOWDIn6QTs.
  - `LC_TERMINAL=iTerm2` and `LC_TERMINAL_VERSION` survive ssh because ssh forwards `LC_*` by default. `LC_TERMINAL_VERSION` was observed locally; `LC_TERMINAL` was not, so it is unconfirmed.
  - `ITERM_SESSION_ID` is set per session. Source: RN.
- **Kitty protocols.** Probe Kitty graphics with `a=q` + DA1 and Kitty keyboard with `CSI ? u` + DA1. Sources: https://sw.kovidgoyal.net/kitty/graphics-protocol/; https://sw.kovidgoyal.net/kitty/keyboard-protocol/.
- **Cell size and colours.** Query `OSC 1337 ; ReportCellSize`, `OSC 11 ; ?` and DSR 996. Source: ESC; RN.

## What this means for bcome

- **Can rely on:** true colour, SGR mouse with hover (1003/1006), synchronized output (2026), focus reporting, bracketed paste and OSC 8 links opened by Cmd-click. All of these have been present since 3.5.0 or earlier.
- **Can rely on:** knowing when iTerm2 switches between light and dark. Use DSR 996 and DECSET 2031 from 3.6.6, OSC 11 queries as a fallback, or dual-mode SGR colours so iTerm2 switches them itself. This fits a palette with defined light and dark variants.
- **Can use, with care:** progress (OSC 9;4), session status (OSC 21337), notifications (OSC 9) and tab colour. They are cheap ways to show long kubectl work outside the full-screen view. Gate each on the iTerm2 version or on `TERM_FEATURES`.
- **Can use, with care:** pointer shapes (OSC 22). Honour them only on iTerm2 3.7.0 or later, because earlier versions ignored them while mouse reporting was on.
- **Must not rely on:** Kitty graphics animation, or frequent image redraws as the main way to draw a live UI. Animation is refused. Image performance is unpublished, and the Kitty path was still being fixed in November 2026. Draw live views with text, box-drawing and colour. Keep images optional and static: charts drawn once, replaced by image ID.
- **Must not assume** Option sends Alt or Meta. Offer keybindings that do not need Option, or detect the Kitty keyboard protocol and use it. Always pop the keyboard mode on exit.
- **Must not use** emoji that need VS16 for layout in the alternate screen. Avoid emoji in aligned columns. Nerd Font glyphs need a fallback, because users may not have the font.
- **Must detect, not sniff:** query features (`TERM_FEATURES`, XTVERSION, DECRQM, Kitty `a=q`), with short timeouts. Degrade cleanly when the answers are missing, for example under tmux, ssh or another terminal.
- **Must keep** frame updates small and wrapped in 2026. iTerm2 may be running at 30 fps (low-power) or without the GPU renderer, and heavy output lowers its frame rate.
