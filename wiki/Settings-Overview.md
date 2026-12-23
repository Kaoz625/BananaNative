# Settings overview

Banana Native has settings in three places: the **Settings** page on the home screen, each game's own page (the **...** button on its card, or a long press), and the **in-game panel** that slides over a running game. This page says which place holds what, and which value wins when the same setting is set in more than one.

<!-- TODO screenshot: Home screen with the Settings button and a game card with its ... button -->

## The three places

| Place | How to open it | What it holds | When a change applies |
|---|---|---|---|
| **Settings** (home screen) | the settings button on Home | defaults for every game, plus app-wide items (GPU driver, folders, users, help) | at the next game start |
| **Game page** | the **...** on a game's card, or a long press on it | that one game's values. Tabs: **Picture**, **Speed**, **Controls**, **Game** (mods, cheats, amiibo), **Saves** (also **Import BCAT...**), **Files and setup**. A row you never changed can be behind **More** | at the next game start (a few rows are marked as live) |
| **In-game panel** | swipe in from the right edge, the phone's Back, a long press on the on-screen controls' show / hide button, or a controller (Home, or hold - and +) | the settings that can change while the game runs | at once, and kept for the next start |

Details: [Settings: Performance](Settings-Performance) · [Settings: Game](Settings-Game) · [Settings: Controls](Settings-Controls) · [Settings: Advanced](Settings-Advanced) · [The in-game panel](Side-Panel-In-Game) · [Cheats](Cheats).

## Which value wins

For a setting that exists both globally and per game, the app looks in this order and takes the first value it finds:

1. The value you set for this game (game page or in-game panel).
2. The value the game's profile **recommends for your phone** (see below), when there is one.
3. The default you set in **Settings** on the home screen.
4. The built-in default.

A game page row that follows the lower levels says **Default** (or **Recommended**). A short line on the game page says "For this game only. Default follows Settings."

An `env.txt` file or a game's own environment lines (Advanced > Extra environment) are for testers and win over all of the above. A player does not need them.

## Recommended for this phone

Some games have a **Recommended for this phone** card at the top of the game's settings. The game's profile can recommend a resolution preset, a GPU driver, an upscaler, a frame rate cap and so on, chosen by what your phone's GPU driver reports (never by a phone's name). The card has two choices:

- **Recommended**: the values the profile gives for your phone. If you changed some of them, the card says "You changed N of these", and picking **Recommended** (after a confirmation) puts those back and keeps your other settings.
- **Custom**: keeps your own values. It changes nothing by itself.

Each row that has a recommendation shows a **Recommended** tag, or **Changed** with a line "Recommended: …" under the value. A game without a recommendation has a **Reset to defaults** button in its place; it makes the game follow the global settings again (the Extra environment lines are kept).

Which games recommend what is on each game's page in [Games](Games).

## What is on the Settings page

| Section | Row | What it is |
|---|---|---|
| General | **Language** (the app's own language: Spanish, Turkish, Chinese (Simplified and Traditional), French, Arabic, Polish, Korean, Ukrainian, German, Italian, Portuguese (Brazil); machine translated, not yet reviewed; "System default" follows the phone), **Theme** (light, dark or the phone's), **Background**, **Home layout** (sideways tiles, a grid with names, or a list), **UI sounds**, **My sound** | the launcher's look: bananas, your own picture, a tick when the focus moves |
| General | **Show experimental games** | Shows or hides experimental titles in builds that offer this choice. |
| Game defaults | **Resolution**, **Frame rate cap**, **Use fast cores**, **Upscaler**, **FSR sharpness**, **Dynamic resolution**, **Frame generation**, **Screen fit**, **Picture size**, **Pause on return** | [Settings: Performance](Settings-Performance) |
| Game defaults | **Volume** | the app's output level, 0-100 % in 5 % steps; also per game and in the in-game menu |
| Game defaults | **Screen rotation** | [Settings: Controls](Settings-Controls) |
| Game defaults | **GPU driver** | [GPU drivers](GPU-Drivers) |
| Game defaults | **Time of day** | [Settings: Game](Settings-Game#time-of-day) |
| Controllers | **On-screen controls**, **Show / hide button**, **Touch controls style**, **Rumble**, **Button layout**, **Button mapping**, **Motion sensitivity**, **Player 1** | [Settings: Controls](Settings-Controls) |
| While playing | **Performance overlay**, **Shader counter** | [Settings: Performance](Settings-Performance#performance-overlay) |
| While playing | **Show startup log** | on: the boot log shows over the black screen until the game draws its first frame; off: one "starting" line instead. Crashes still show either way, and the log is always saved ([Troubleshooting](Troubleshooting)). Default off |
| While playing | **Controller: in-game panel**, **In-game panel look** | [Settings: Controls](Settings-Controls) |
| Storage | **Folders**, **Storage**, **Keep the screen on during setup** | [Saves and storage](Saves-and-Storage), [First start and Prepare](First-Start-and-Prepare) |
| App updates | **Check for updates** | shows the version; see [Updates](Updates) |
| App updates | **Update channel** | **Stable** (weekly releases and critical fixes, the default), **Hotfix** (also the small fixes between the weekly ones) or **Preview** (also early builds of bigger changes, for testers); see [Updates](Updates#update-channels-stable-and-hotfix) |
| App updates | **Back up saves before updating** | on (default): before an in-app update installs, every changed save is copied to `save-backups/<title ID>/` next to your games, outside the app's storage; see [Updates](Updates#back-up-saves-before-updating) |
| App updates | **Update shaders automatically** | [Updates](Updates) |
| Help and about | **Player wiki** | opens this wiki in the browser; the same button is in Home's header, left of Settings |
| Help and about | **Readiness check**, **Graphics self-test**, **Share log**, **Tester settings** | [Troubleshooting](Troubleshooting) |
| Help and about | **Advanced** | every switch with a search box: [Settings: Advanced](Settings-Advanced) |
| Help and about | build tag, the games this build includes | the list tells you whether your game is in this app |

**Users** is not on this page: it is the round button with your letter at the top right of Home (**Player ID**, **Choose a picture**, **Use an icon instead**).

Each game's own page can override the game defaults.

### Tester settings

**Settings > Help and about > Tester settings** is off by default. For a game that offers **Resolution** choices (such as Ocarina of Time), it shows or hides the rows made for testing: **Advanced** resolution (window and 3D scene set apart), **Upscaler** and **Dynamic resolution**. Values you set while it was on keep applying while the rows are hidden.

## Sources

`GameSettings.java`, `MainActivity.java` (`buildSettings`), `Prefs.java`, `Recommend.java`, `android/README.md` (Recommended settings).

Use **Report compatibility** on a game's settings page when available to share how it runs. Include the display mode and resolution when reporting performance. Review the report before posting and attach any log separately.
