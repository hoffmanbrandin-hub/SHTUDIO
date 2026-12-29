# Shtudio Sounds

Your own sound-effect library, like MyInstants or Splice but for your own files.

- **Start:** `start-shtudio.bat` in the main folder starts it with the other apps (the launcher's **Sounds** button opens it), or double-click `start-windows.bat` here for Sounds alone. It opens in its own window at http://127.0.0.1:8768. It needs only Python and ffmpeg, with no packages to install.
- **Sounds:** files you drop on the window, or a `.zip` pack, are copied to `<library>\Sounds` (default: `Downloads\VidGrab\Sounds`). **+ Add a folder…** makes another folder searchable, such as Splice samples or downloaded packs, without moving or changing anything in it.
- **Find:** type to search names, packs and tags. Packs are the first folder level. Filter by length.
- **Keys:**
  - `↑ ↓`: move through the list, and each sound plays as you go.
  - `Space`: play or stop.
  - `F`: favourite.
  - `T`: tag.
  - `/`: search.
  - `Ctrl+E`: show the file in Explorer.
- **Into CapCut:** drag a row onto a folder or the desktop, or use **Show in folder** and drag the file from Explorer into CapCut.
- **Freesound:** search freesound.org with a free API key (freesound.org/apiv2/apply; **Change key** to replace it). **Save** keeps the high-quality preview MP3 in `Sounds\Freesound` together with its licence.
  - **CC0:** free to use, no credit needed.
  - **CC BY:** credit the author. **Credits** gives you the lines for the video description.
  - **CC BY-NC:** not allowed on a monetised channel.
- **Other apps:** the Shtudio / Sounds / Scout switch at the top of the side bar opens the other Shtudio apps, if they are running.

Everything the app knows (index, tags, favourites, the Freesound key) is stored in `Sounds\.sounds.json`.
