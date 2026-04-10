# Bomet University Debating Club Website

A deployable Flask project for the Bomet University Debating Club.

## Included features
- White-first professional design with blue and green accents
- Member registration form
- Registration fee page fixed at KES 50
- Till number set to 1144516
- Payee display name set to **Debating Club Bomet University**
- Hidden admin login route at `/club-admin-login`
- Admin credentials seeded as:
  - Username: `kibe`
  - Password: `kibe@123`
- Excel export for members and payments
- Leaders upload section
- Events gallery upload section
- M-Pesa Daraja STK flow prepared

## Project structure
- `app.py` - main Flask app
- `templates/` - HTML templates
- `static/uploads/` - logo and uploaded images
- `requirements.txt` - Python dependencies
- `render.yaml` - Render deployment config
- `.env.example` - environment variable example

## Local setup
```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

On Windows PowerShell:
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

## Render deployment
1. Upload the project to GitHub.
2. Create a new Web Service on Render.
3. Connect the repository.
4. Render will detect `render.yaml`.
5. Add your live M-Pesa credentials in environment variables.
6. Deploy.

## M-Pesa note
Real STK push requires valid Daraja credentials:
- Consumer key
- Consumer secret
- Passkey
- Callback URL

Without those, the app stores payment records as pending.
