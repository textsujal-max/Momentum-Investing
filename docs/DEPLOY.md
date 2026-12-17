# Put Momentum Lab on the web (Streamlit Community Cloud, free)

You do these steps once, in your browser. About 10 minutes.

1. **Merge the pull request** on GitHub (green "Merge" button) so the new app is on the `main` branch.
2. Go to **https://share.streamlit.io** and sign in with your GitHub account. Allow Streamlit to see your
   private repositories when it asks.
3. Click **Create app** → **Deploy a public app from GitHub** (you will make it private in step 6).
   - Repository: `textsujal-max/Momentum-Investing`
   - Branch: `main`
   - Main file path: `app/Home.py`
   - App URL: pick a name, e.g. `momentum-lab-sujal`
4. Click **Advanced settings**:
   - Python version: **3.12**
   - Secrets: paste one line (choose your own password):
     ```
     app_password = "choose-a-long-password"
     ```
   Click **Save**.
5. Click **Deploy**. The first start takes 3 to 5 minutes (it installs the packages). Then the app opens
   on "This month".
6. Make it private: in the app, click **Share** (top right) → set **Who can view this app** to
   **Only specific people** → add your own email. Free accounts can have one private app.
7. Open the link on your phone, sign in with the same email, then type your app password.

## Good to know
- Every merge to `main` updates the app automatically.
- The app sleeps after 12 hours with no visitors; the next visit wakes it in about a minute.
- If the app was already deployed from `app.py` (the older v1), open its **⋮ menu → Settings** and change the
  main file to `app/Home.py`, or delete it and follow the steps above.
- New prices arrive every Saturday through the "weekly data update" GitHub Action. If NSE blocks GitHub's
  computers (you will get an issue titled "Weekly data update failed"), run on your computer:
  ```
  pip install -r requirements-dev.txt
  python pipeline/update_data.py .cache
  git add data && git commit -m "Weekly data" && git push
  ```

## Run it on your own computer
```
pip install -r requirements.txt
streamlit run app/Home.py
```
