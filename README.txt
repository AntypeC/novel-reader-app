Novel reader app
================
The app cannot be opened by double-clicking index.html. Browsers only allow its offline
features from a web address, so it needs to be started once from here:

  Linux or Mac : run start-linux-mac.sh   (in a terminal:  sh start-linux-mac.sh)
  Windows      : double-click start-windows.bat

Your browser opens http://localhost:8780/ . Always use that exact address: books are saved
per address. After the first visit the app keeps working with the window closed, as long as
you open the same address (or install it from the browser menu: "Install app").

If it says the app is already running, an earlier start is still open: it just opens the app.
If it says the port is used by another program, close that program first.

Putting the folder on any web host (GitHub Pages, for example) works too, with no launcher.

Edge narration
--------------
Downloads > Narration saves the narrator's voice for the chapters you tick, so they play with no
connection. It uses the same local Edge TTS server as the userscript (127.0.0.1:8765): start that
server first, then start this app with the launcher. Saving works only when the app is started with the
launcher. Playing saved narration needs nothing running.

Library folder
--------------
The "library" folder next to this program receives books, Bilibili audio and narration that the userscript
sends (Downloads > Send to the app). The app adds them by itself and moves the files to library/added.
Only this computer can use it.
