# Novel Reader for Android

The reader app with the Edge voice, running on the phone itself.

1. Install Termux from F-Droid and open it.
2. `pkg install -y git python`
3. `git clone https://github.com/AntypeC/novel-reader-app.git`
4. `bash novel-reader-app/start-android.sh`
5. Open `http://localhost:8780/` in Chrome, then "Add to Home screen".

Later, run only step 4: it also fetches updates. The Edge voice needs Termux running and internet. Saved books and saved narration need neither.
