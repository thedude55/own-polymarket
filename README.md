# Polymarket Clone

A simple, fully local prediction market app built with Python and FastAPI. All data is stored in memory and resets when the app restarts.

## Features

- **No Authentication**: Simply select a user from a dropdown to act as that user
- **LMSR Pricing**: Uses Logarithmic Market Scoring Rule for automatic price discovery
- **In-Memory Storage**: All data (users, markets, positions) stored in memory
- **Admin Dashboard**: Admin user can create, resolve, and cancel markets, plus adjust user balances
- **Seed Data**: Pre-seeded with 10 users ($10 each) and 1 admin ($100), plus 2 example markets

## Quick Start

1. **Install dependencies:**
   ```bash
   pip install fastapi uvicorn jinja2 python-multipart
   ```

2. **Run the app:**
   ```bash
   uvicorn main:app --reload
   ```

3. **Open your browser:**
   Navigate to `http://localhost:8000`

## Usage

1. **Select a User**: Use the dropdown in the navigation bar to select a user:
   - `user1` through `user10`: Each has $10
   - `admin`: Has $100 and can manage markets

2. **View Markets**: Browse open and resolved markets on the home page

3. **Trade**: Click on a market to view details and buy/sell shares

4. **Admin Functions**: If you're logged in as `admin`, click "Admin" in the navigation bar to:
   - Create new markets
   - Resolve markets (pays $1 per share to winners)
   - Cancel markets
   - Adjust user balances

## How It Works

### LMSR (Logarithmic Market Scoring Rule)

The app uses LMSR for automatic price discovery:

- **Cost Function**: C(q) = b × log(Σ exp(q_j / b)) where b = 100
- **Prices**: Automatically calculated from current market positions
- **Shares**: When you buy, you pay a cost that increases with the number of shares
- **Resolution**: Winning shares pay $1 each, losing shares pay $0

### Seed Data

On startup, the app automatically creates:
- 10 regular users (`user1` through `user10`) with $10 each
- 1 admin user (`admin`) with $100
- 2 example markets (one binary, one multi-outcome)

### Data Storage

All data is stored in memory:
- Users and balances
- Markets and their status
- User positions (shares held)
- Market quantities (for LMSR calculations)

**Note**: Restarting the app resets all data back to the seed state.

## Project Structure

```
.
├── main.py              # FastAPI app with routes and LMSR logic
├── requirements.txt     # Python dependencies
├── README.md           # This file
└── templates/          # Jinja2 HTML templates
    ├── base.html       # Base template with navigation
    ├── home.html       # Home page with market listings
    ├── market.html     # Market detail page with trading
    └── admin.html      # Admin dashboard
```

## Deployment

This app can be deployed to Vercel using serverless functions. The code is structured to work with Vercel's Python runtime.

## License

MIT

