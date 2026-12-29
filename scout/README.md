# Shtudio Scout

(It was called Idea Scout.)

Shows what's working in your niche on YouTube right now. It uses the YouTube Data API and downloads nothing.

- **Start:** `start-shtudio.bat` in the main folder starts it with the other apps (the launcher's **Scout** button opens it), or double-click `start-windows.bat` here for Scout alone. It opens at http://127.0.0.1:8769 and needs only Python.
- **Key:** you need a free YouTube Data API v3 key. The app walks you through getting one in about 5 minutes; change it later with the **YouTube key** button (top right). A free key allows 10,000 units a day; one scan uses about 300–700.
- **Videos:** each video gets four scores:
  - **views/day**;
  - **× normal**: views compared with the median of the channel's last 20 uploads, the classic outlier score;
  - **× subs**: views compared with the channel's subscribers;
  - its length and age.

  You can filter to long or short videos, by channel size, or by title words. ☆ keeps a video in Ideas with a note about your own angle.
- **Patterns:** what the top quarter does more than the rest: title shapes (caps, numbers, questions…), title words, heroes in titles, length, and upload day and time in your own time zone.
- **Other apps:** the Shtudio / Sounds / Scout switch (top right) opens the other Shtudio apps, if they are running.
- Scans are saved in `<library>\Scout` (the newest 30). **Export CSV** opens a scan in Excel or Sheets. Hero names come from Shtudio's Deadlock icon download when it exists, otherwise from a built-in list.
