<img src="src/web/logo.svg" width="96" alt="Reelabel logo">

# Reelabel

A Windows app that labels your films and tidies your TV shows, using [TMDB](https://www.themoviedb.org/).

- **Films:** finds each film from its file name and writes the title, year, director and IMDb ID into the file.
- **TV shows:** works out which show and episodes a folder holds, then renames the folder and files to match.
- **Your own naming formats**, one for films and one for TV, with exceptions for single films, shows or episodes.
- **Folder watching:** tags and sorts new files by itself, when the match is clear.

Clear matches are marked ready. Anything doubtful waits for you to choose, with covers, IMDb and TMDB links and a search box to help. Unless you turn on folder watching, nothing is changed until you press a button.

![Films ready to tag, showing the tags now and after tagging](docs/films-ready.png)

## Install

Download `ReelabelSetup.exe` from the [latest release](https://github.com/c77Xa7/reelabel/releases/latest) and run it. It installs to Program Files and adds an uninstaller. It is not code-signed, so Windows may warn you: choose **More info**, then **Run anyway**.

## You need

- Windows 11, or Windows 10 with the Microsoft Edge WebView2 Runtime (without it, Reelabel opens in your browser)
- **Your own TMDB API key.** It is free: create a TMDB account, then copy your key from [Settings > API](https://www.themoviedb.org/settings/api). No key is included.

## Films

**Input:** a folder of `.mkv`, `.mp4` or `.m4v` files, directly in it or in subfolders, named like `Title (Year)`.

**Output:** the same files, with new tags. They keep their names unless you choose a naming format. For example, `Heat (1995).mkv` gets:

| Tag | Value |
|---|---|
| Title | Heat |
| Year | 1995 |
| Director | Michael Mann |
| IMDb ID | tt0113277 |

- Existing Title and Comment tags are replaced or removed. The video and audio are not re-encoded, and the file's date is kept.
- `.avi` files cannot hold these tags, so only an old title or comment is cleared from them.
- **Edit** lets you type your own tags and file name for one film.
- Renames can be undone. Tags have no undo button, but the old ones are saved first, in `old-tags-backup.jsonl`.

When a name has no clear match, you pick the film:

![Choosing a match for a misspelt film](docs/films-match.png)

## TV shows

**Input:** a folder that holds one folder for each show.

**Output:** the same files, renamed and moved into this layout:

```
Before   The Wire\s01\the.wire.s01e02.720p.mkv
After    The Wire (2002)\Season 1\The Wire - S01E02 - The Detail.mkv
```

- A show with only one season keeps its episodes straight in the show folder. Specials go in `Specials`.
- Subtitles are renamed with their episode. Files it cannot place keep their names.
- Sorting only renames and moves files. It never deletes or overwrites them, and each sort can be undone.
- A show can have its own naming format, and any episode its own name.

![A show ready to sort, with old and new file names](docs/tv-ready.png)

## Naming formats

Choose a ready-made format in Settings, or write your own. A `\` makes a folder, and Settings shows an example as you type.

| Field | Films | TV |
|---|---|---|
| `{title}` | Film title | Episode title |
| `{show}` | | Show title |
| `{year}` | Year | Year the show began |
| `{season}` `{episode}` | | 1, 2 |
| `{ss}` `{ee}` | | 01, 02 |
| `{director}` | Director | |
| `{imdb}` `{tmdb}` | IDs | IDs of the show |

```
{title} ({year})\{title} ({year})
{show} ({year})\Season {season}\{show} - S{ss}E{ee} - {title}
```

Changing a format renames nothing by itself. Files that no longer match move to **Ready to tag** or **Ready to sort**.

![Settings: naming formats for films and TV](docs/settings.png)

## Watching folders

Turn it on in Settings, for films, TV or both. New files are handled a few minutes after they finish copying, if the match is clear. Anything doubtful waits for you, and files that were already there are left alone. Loose episodes at the top of the TV folder are moved into their show.

Folders are only watched while Reelabel is running. It can stay beside the clock when you close the window, and start with Windows.

## Deleting

Films, episodes and whole shows can be deleted from their pages, after you confirm. Local drives use the Recycle Bin. **Network and USB drives have none, so deleting there is permanent**, and Reelabel says so first.

## Your data

Settings, choices, undo history and a log are kept in `%LOCALAPPDATA%\Reelabel`. Your TMDB key is saved there too, as plain text in `settings.json`, so don't share that file.

The app connects only to TMDB: it sends the titles, years and IDs it needs to look up, plus your key, and loads covers. It has no accounts or tracking.

Try it on a few files first, and keep a backup of anything you can't replace.

## Run or build it

You need Python 3.13 and [MKVToolNix](https://mkvtoolnix.download/).

```powershell
pip install -r requirements.txt
python src\app.py
```

To build the installer, copy `mkvpropedit.exe` and `mkvextract.exe` from MKVToolNix into a folder called `mkv` beside `build.bat`, then run:

```powershell
.\build.bat
```

This makes `dist\ReelabelSetup.exe`.

## Credits

This product uses the TMDB API but is not endorsed or certified by TMDB. MKV files are tagged with MKVToolNix (GPL v2). Licences for the bundled software are in [`licenses`](licenses).
