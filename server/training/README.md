# Hand Gesture Classifier Training Pipeline

Trains a scikit-learn classifier on 11 HaGRIDv2 gesture classes (`palm`, `fist`, `peace`, `one`, `like`, `dislike`, `ok`, `rock`, `call`, `mute`, `no_gesture`) using MediaPipe-style 21-landmark normalized `(x, y)` features and exports `server/gesture_model.joblib` for `server/vision.py`.

## Prerequisites (Windows PowerShell)

From the repository root (`D:\robot-hardware`), using **Python 3.12** (Python 3.9–3.12 required for `mediapipe==0.10.21`):

```powershell
py -3.12 -m venv server\.venv
.\server\.venv\Scripts\Activate.ps1
pip install -r server\requirements.txt
```

## Run Pipeline in Order (Windows PowerShell)

1. **Download HaGRIDv2 annotations with landmarks** (`~686 MB` zip into `server\training\data\`):
   ```powershell
   .\server\.venv\Scripts\python.exe server\training\download_data.py
   ```

2. **Extract wrist-centered, palm-scaled, chirality-mirrored landmark features** (and verify zero `user_id` overlap between train and val):
   ```powershell
   .\server\.venv\Scripts\python.exe server\training\extract_features.py
   ```

3. **Train & compare models** (`LogisticRegression`, `RandomForest`, `MLP`) and save the best model to `server\gesture_model.joblib`:
   ```powershell
   .\server\.venv\Scripts\python.exe server\training\train.py
   ```

4. **Evaluate on validation set** (prints accuracy, per-class precision/recall, top confused pairs, and saves `server\training\confusion_matrix.png`):
   ```powershell
   .\server\.venv\Scripts\python.exe server\training\evaluate.py
   ```

5. **Test live on your laptop webcam** (press `q` to quit):
   ```powershell
   .\server\.venv\Scripts\python.exe server\live_demo.py
   ```
