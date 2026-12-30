<img src="src/web/logo.svg" width="96" alt="Reelabel logo">

# Reelabel

A Windows app that labels your films and tidies your TV shows, using [TMDB](https://www.themoviedb.org/).

- **Films:** finds each film from its file name and writes the title, year, director and IMDb ID into the file.
- **TV shows:** works out which show and episodes a folder holds, then renames the folder and files to match.

Clear matches are marked ready. Anything doubtful waits for you to choose, with covers, IMDb and TMDB links and a search box to help. Nothing is changed until you press a button.

![Films ready to tag, showing the tags now and after tagging](docs/films-ready.png)

## Install

Download `ReelabelSetup.exe` from the [latest release](https://github.com/c77Xa7/reelabel/releases/latest) and run it. It installs to Program Files and adds an uninstaller. It is not code-signed, so Windows may warn you: choose **More info**, then **Run anyway**.

## You need

- Windows 11, or Windows 10 with the Microsoft Edge WebView2 Runtime (without it, Reelabel opens in your browser)
- **Your own TMDB API key.** It is free: create a TMDB account, then copy your key from [Settings > API](https://www.themoviedb.org/settings/api). No key is included.

## Films

**Input:** a folder of `.mkv`, `.mp4` or `.m4v` files, directly in it or in subfolders, named like `Title (Year)`.

**Output:** the same files under the same names, with new tags. For example, `Heat (1995).mkv` gets:

| Tag | Value |
|---|---|
| Title | Heat |
| Year | 1995 |
| Director | Michael Mann |
| IMDb ID | tt0113277 |

- Existing Title and Comment tags are replaced or removed. The video and audio are not re-encoded, and the file's date is kept.
- `.avi` files cannot hold these tags, so only an old title or comment is cleared from them.
- There is no undo button for film tags. The old tags are saved first, in `old-tags-backup.jsonl`.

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
- Files are only renamed and moved, never deleted or overwritten. Each sort can be undone.

![A show ready to sort, with old and new file names](docs/tv-ready.png)

## Your data

Settings, choices, undo history and a log are kept in `%LOCALAPPDATA%\Reelabel`. Your TMDB key is saved there too, as plain text in `settings.json`, so don't share that file.

![Settings: film folder, TV folder and TMDB key](docs/settings.png)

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
