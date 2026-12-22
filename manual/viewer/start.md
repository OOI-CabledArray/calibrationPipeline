# Start the viewer

The viewer is a [Streamlit](https://docs.streamlit.io) app that opens in your web browser locally. It reads results already stored in the repository, so it needs no OOI account.

## You need

- [Python 3.12](https://www.python.org/downloads/) or newer
- [Git](https://git-scm.com/downloads), version 2.27 or later
- [Git LFS](https://git-lfs.com), for one large result file. Git for Windows includes it; on macOS and Linux install it separately

## 1. Get the code and results

These commands fetch only what the viewer reads and the script that pulls raw data. The raw sensor data is not in the repository; to look at it, see [Raw data](../provenance.md#raw-data).

```
git lfs install
git clone --filter=blob:none --sparse https://github.com/OOI-CabledArray/calibrationPipeline.git
cd calibrationPipeline
git sparse-checkout set app_pages assets config outputs rca_sal scripts .streamlit
```

To rerun the calibrations as well, see [Provenance](../provenance.md#run-it-again).

## 2. Install

=== "Windows"

    ```
    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    ```

=== "macOS and Linux"

    ```
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    ```

## 3. Start

=== "Windows"

    ```
    .venv\Scripts\python -m streamlit run app.py
    ```

=== "macOS and Linux"

    ```
    .venv/bin/python -m streamlit run app.py
    ```

Open <http://localhost:8501>. Press `Ctrl+C` in the terminal to stop it.

![The viewer open on the Deployments page](../assets/screens/deployments.png)
/// figure-caption
The viewer. Pages are on the left; the run (year and site) is chosen in the same sidebar.
///

## If something goes wrong

| What you see | What to do |
|---|---|
| `Port 8501 is not available` | Add `--server.port 8502` to the start command and open that port |
| `No module named streamlit` | Step 2 used a different Python. Start with the one in `.venv` |
| The 2020 Slope Base oxygen pages show an error | Git LFS was missing when you cloned. Install it, then run `git lfs install` and `git lfs pull` |
| `No module named zarr` on a raw data pull | Run the install line of step 2 again |
| No runs in the **Run** list | The `outputs` folder is missing. Run the `git sparse-checkout` line again |

## Share it on your network

Add `--server.address 0.0.0.0` to the start command. Others can then open `http://<your computer>:8501`. The viewer has no login, so do this only on a network you trust.
