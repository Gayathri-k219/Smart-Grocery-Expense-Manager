# Smart Grocery & Expense Manager

A Flask web app for grocery purchase tracking, household budgets, spending analysis, Bayesian-style probability estimates, rule-based suggestions, unusual-expense flags, and shopping-list planning.

## Features
- User registration and login with Werkzeug password hashing
- User-specific grocery purchase records
- Monthly budgets and expense summaries
- Category-wise charts and monthly history
- Bayesian-style high-spending probability estimate
- Rule-based smart suggestions
- Robust unusual-purchase flags (requires enough category history)
- Shopping list and budget-based list optimizer
- SQLite database created automatically

## Local setup
1. Install Python 3.10 or newer.
2. Open a terminal in this project folder.
3. Create a virtual environment:
   - Windows: `py -m venv .venv` then `.venv\\Scripts\\activate`
   - macOS/Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
4. Install packages: `pip install -r requirements.txt`
5. Set a secret key for local use:
   - Windows PowerShell: `$env:SECRET_KEY="a-long-random-secret"`
   - macOS/Linux: `export SECRET_KEY="a-long-random-secret"`
6. Run: `python app.py`
7. Visit http://127.0.0.1:5000 and register an account.

The SQLite database is created at `instance/grocery.db`.

## AI logic
- Bayesian-style estimate: uses recent and historical monthly totals plus smoothed prior/evidence probabilities to estimate the chance that spending is in a high-spending state. This is an educational, transparent probabilistic model, not a trained forecasting model.
- Smart suggestions: transparent rules based on budget usage, category share, and repeated purchases.
- Unusual purchase detection: robust median/MAD threshold within each category, only after at least five records.
- Budget optimizer: 0/1 knapsack-style dynamic programming to choose the maximum number of unpurchased list items within the entered budget. It is a planning aid; it does not compare live store prices.

## Deployment (Render)
1. Push this project to a GitHub repository.
2. In Render, create a new Web Service and connect that repository.
3. Use build command `pip install -r requirements.txt`.
4. Use start command `gunicorn app:app`.
5. Add environment variable `SECRET_KEY` with a long random value.
6. Deploy.

Important: Render's local filesystem may be ephemeral. For a real multi-user production deployment, use a managed persistent database such as PostgreSQL and update the database layer. The included SQLite setup is suitable for local development and a classroom demonstration; do not store sensitive financial information in a public demo without adding stronger production controls, HTTPS, CSRF protection, backups, and a persistent database.
