"""
Polymarket-like prediction market app
Fully local, in-memory, no authentication - users just select their name
"""
from decimal import Decimal
from typing import Dict, List, Optional
import math
from collections import defaultdict

from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

# Initialize FastAPI app
app = FastAPI(title="Polymarket Clone")

# Templates
templates = Jinja2Templates(directory="templates")

# ============================================================================
# In-Memory Data Storage
# ============================================================================

# Users: username -> {balance, is_admin}
users: Dict[str, Dict] = {}

# Markets: market_id -> {title, description, outcomes, status, resolved_outcome, quantities}
markets: Dict[int, Dict] = {}
market_counter = 0

# Positions: (username, market_id, outcome_index) -> shares
positions: Dict[tuple, Decimal] = defaultdict(lambda: Decimal("0"))

# Investments: (username, market_id, outcome_index) -> dollar_amount_invested
investments: Dict[tuple, Decimal] = defaultdict(lambda: Decimal("0"))

# Entry prices: (username, market_id, outcome_index) -> weighted average entry price
# We track this as (total_investment, total_price_weighted) to calculate weighted average
entry_price_data: Dict[tuple, Dict] = defaultdict(lambda: {"total_investment": Decimal("0"), "total_price_weighted": Decimal("0")})

# ============================================================================
# LMSR Pricing Logic
# ============================================================================

LMSR_B = Decimal("100")  # Liquidity parameter


def cost_function(quantities: List[Decimal]) -> Decimal:
    """Calculate LMSR cost function: C(q) = b * log(sum_j exp(q_j / b))"""
    if not quantities or all(q == 0 for q in quantities):
        return Decimal("0")
    
    b = LMSR_B
    exp_sum = sum(math.exp(float(q / b)) for q in quantities)
    return b * Decimal(math.log(exp_sum))


def calculate_prices(quantities: List[Decimal]) -> List[Decimal]:
    """Calculate prices for each outcome using LMSR"""
    if not quantities or all(q == 0 for q in quantities):
        # Equal probabilities if no trades
        num_outcomes = len(quantities)
        return [Decimal("1") / Decimal(str(num_outcomes))] * num_outcomes
    
    b = LMSR_B
    exp_values = [math.exp(float(q / b)) for q in quantities]
    exp_sum = sum(exp_values)
    
    return [Decimal(str(exp_values[i])) / Decimal(str(exp_sum)) for i in range(len(quantities))]


def calculate_shares_to_buy(
    market_id: int, outcome_index: int, dollar_amount: Decimal
) -> Decimal:
    """Calculate how many shares can be bought for a given dollar amount"""
    market = markets[market_id]
    quantities = market["quantities"]
    
    # Current cost
    current_cost = cost_function(quantities)
    
    # New quantities after buying
    new_quantities = quantities.copy()
    new_quantities[outcome_index] += dollar_amount
    
    # New cost
    new_cost = cost_function(new_quantities)
    
    # Shares bought = cost increase
    shares_bought = new_cost - current_cost
    
    return shares_bought


def buy_shares(market_id: int, outcome_index: int, dollar_amount: Decimal) -> Decimal:
    """Execute a buy order and update quantities"""
    market = markets[market_id]
    quantities = market["quantities"]
    
    shares_bought = calculate_shares_to_buy(market_id, outcome_index, dollar_amount)
    
    # Update quantities
    quantities[outcome_index] += dollar_amount
    
    return shares_bought


def sell_shares(market_id: int, outcome_index: int, shares_to_sell: Decimal) -> Decimal:
    """Execute a sell order and return dollar amount received"""
    market = markets[market_id]
    quantities = market["quantities"]
    
    # Current cost
    current_cost = cost_function(quantities)
    
    # Use binary search to find the dollar amount
    low = Decimal("0")
    high = quantities[outcome_index]  # Can't sell more than we have
    target_dollar = Decimal("0")
    
    for _ in range(50):  # Binary search iterations
        mid = (low + high) / 2
        test_quantities = quantities.copy()
        test_quantities[outcome_index] -= mid
        new_cost = cost_function(test_quantities)
        shares_from_sell = current_cost - new_cost
        
        if abs(shares_from_sell - shares_to_sell) < Decimal("0.0001"):
            target_dollar = mid
            break
        elif shares_from_sell < shares_to_sell:
            high = mid
        else:
            low = mid
            target_dollar = mid
    
    # Update quantities
    quantities[outcome_index] -= target_dollar
    
    return target_dollar


# ============================================================================
# Helper Functions
# ============================================================================

def get_current_user(request: Request) -> Optional[str]:
    """Get current user from query parameter or form"""
    # Check query params first
    username = request.query_params.get("user")
    if username and username in users:
        return username
    
    # Check form data if available (for POST requests)
    try:
        form = request._form
        if form and "current_user" in form:
            username = form["current_user"]
            if username and username in users:
                return username
    except:
        pass
    
    return None


# ============================================================================
# Routes
# ============================================================================

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, user: Optional[str] = None):
    """Home page: list all markets"""
    current_user = user if user and user in users else None
    
    # Separate markets by status
    open_markets = [m for m in markets.values() if m["status"] == "open"]
    resolved_markets = [m for m in markets.values() if m["status"] == "resolved"]
    
    # Calculate prices for each market
    for market in open_markets + resolved_markets:
        quantities = market["quantities"]
        market["prices"] = calculate_prices(quantities)
        market["probabilities"] = [float(p * 100) for p in market["prices"]]
    
    user_list = list(users.keys())
    user_balance = None
    if current_user:
        user_balance = float(users[current_user]["balance"])
    
    return templates.TemplateResponse(
        "home.html",
        {
            "request": request,
            "current_user": current_user,
            "user_balance": user_balance,
            "users": user_list,
            "open_markets": open_markets,
            "resolved_markets": resolved_markets,
        },
    )


@app.post("/select-user")
async def select_user(request: Request, user: str = Form(...)):
    """Select current user"""
    if user not in users:
        raise HTTPException(status_code=400, detail="Invalid user")
    return RedirectResponse(url=f"/?user={user}", status_code=303)


@app.get("/market/{market_id}", response_class=HTMLResponse)
async def market_page(request: Request, market_id: int, user: Optional[str] = None):
    """Market detail page"""
    if market_id not in markets:
        raise HTTPException(status_code=404, detail="Market not found")
    
    current_user = user if user and user in users else None
    market = markets[market_id]
    quantities = market["quantities"]
    prices = calculate_prices(quantities)
    probabilities = [float(p * 100) for p in prices]
    
    # Get user positions for this market
    user_positions = {}
    user_balance = None
    if current_user:
        user_balance = float(users[current_user]["balance"])
        for i, outcome in enumerate(market["outcomes"]):
            key = (current_user, market_id, i)
            user_positions[outcome] = float(positions[key])
    
    user_list = list(users.keys())
    
    return templates.TemplateResponse(
        "market.html",
        {
            "request": request,
            "current_user": current_user,
            "user_balance": user_balance,
            "users": user_list,
            "market": market,
            "prices": prices,
            "probabilities": probabilities,
            "user_positions": user_positions,
        },
    )


@app.post("/market/{market_id}/buy")
async def buy_shares_route(
    request: Request,
    market_id: int,
    outcome_index: int = Form(...),
    dollar_amount: float = Form(...),
    current_user: str = Form(...),
):
    """Buy shares in a market"""
    if current_user not in users:
        raise HTTPException(status_code=400, detail="Invalid user")
    
    if market_id not in markets:
        raise HTTPException(status_code=404, detail="Market not found")
    
    market = markets[market_id]
    if market["status"] != "open":
        raise HTTPException(status_code=400, detail="Market is not open")
    
    if outcome_index < 0 or outcome_index >= len(market["outcomes"]):
        raise HTTPException(status_code=400, detail="Invalid outcome")
    
    try:
        dollar_amount = Decimal(str(dollar_amount))
    except:
        raise HTTPException(status_code=400, detail="Invalid dollar amount")
    
    if dollar_amount <= 0:
        raise HTTPException(status_code=400, detail="Dollar amount must be positive")
    
    # Check balance
    user = users[current_user]
    if user["balance"] < dollar_amount:
        raise HTTPException(status_code=400, detail="Insufficient balance")
    
    # Calculate current price BEFORE buying (entry price)
    quantities_before = market["quantities"].copy()
    prices_before = calculate_prices(quantities_before)
    entry_price = prices_before[outcome_index]
    
    # Calculate shares
    shares_bought = calculate_shares_to_buy(market_id, outcome_index, dollar_amount)
    
    # Execute trade
    actual_shares = buy_shares(market_id, outcome_index, dollar_amount)
    user["balance"] -= dollar_amount
    
    # Update position
    key = (current_user, market_id, outcome_index)
    positions[key] += actual_shares
    
    # Track dollar investment and entry price for payout calculation
    investments[key] += dollar_amount
    # Track weighted average entry price
    entry_price_data[key]["total_investment"] += dollar_amount
    entry_price_data[key]["total_price_weighted"] += dollar_amount * entry_price
    
    return RedirectResponse(url=f"/market/{market_id}?user={current_user}", status_code=303)


@app.post("/market/{market_id}/sell")
async def sell_shares_route(
    request: Request,
    market_id: int,
    outcome_index: int = Form(...),
    shares_to_sell: float = Form(...),
    current_user: str = Form(...),
):
    """Sell shares in a market"""
    if current_user not in users:
        raise HTTPException(status_code=400, detail="Invalid user")
    
    if market_id not in markets:
        raise HTTPException(status_code=404, detail="Market not found")
    
    market = markets[market_id]
    if market["status"] != "open":
        raise HTTPException(status_code=400, detail="Market is not open")
    
    if outcome_index < 0 or outcome_index >= len(market["outcomes"]):
        raise HTTPException(status_code=400, detail="Invalid outcome")
    
    try:
        shares_to_sell = Decimal(str(shares_to_sell))
    except:
        raise HTTPException(status_code=400, detail="Invalid shares amount")
    
    if shares_to_sell <= 0:
        raise HTTPException(status_code=400, detail="Shares must be positive")
    
    # Check position
    key = (current_user, market_id, outcome_index)
    current_shares = positions[key]
    
    if current_shares < shares_to_sell:
        raise HTTPException(status_code=400, detail="Insufficient shares")
    
    # Execute trade
    dollar_received = sell_shares(market_id, outcome_index, shares_to_sell)
    user = users[current_user]
    user["balance"] += dollar_received
    
    # Calculate proportion of position being sold
    proportion_sold = shares_to_sell / current_shares if current_shares > 0 else Decimal("0")
    
    # Update position, investment, and entry price data proportionally
    positions[key] -= shares_to_sell
    investment_sold = investments[key] * proportion_sold
    investments[key] -= investment_sold
    entry_price_data[key]["total_investment"] -= investment_sold
    entry_price_data[key]["total_price_weighted"] -= entry_price_data[key]["total_price_weighted"] * proportion_sold
    
    return RedirectResponse(url=f"/market/{market_id}?user={current_user}", status_code=303)


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(request: Request, user: Optional[str] = None):
    """Admin dashboard"""
    if not user or user not in users or not users[user].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    all_users = [
        {"username": u, "balance": float(data["balance"]), "is_admin": data.get("is_admin", False)}
        for u, data in users.items()
    ]
    
    return templates.TemplateResponse(
        "admin.html",
        {
            "request": request,
            "current_user": user,
            "users": all_users,
            "markets": list(markets.values()),
        },
    )


@app.post("/admin/market/create")
async def create_market(
    request: Request,
    title: str = Form(...),
    description: str = Form(...),
    outcomes: str = Form(...),
    current_user: str = Form(...),
):
    """Create a new market"""
    if not current_user or current_user not in users or not users[current_user].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    global market_counter
    market_counter += 1
    
    outcomes_list = [o.strip() for o in outcomes.split(",") if o.strip()]
    if len(outcomes_list) < 2:
        raise HTTPException(status_code=400, detail="Need at least 2 outcomes")
    
    markets[market_counter] = {
        "id": market_counter,
        "title": title,
        "description": description,
        "outcomes": outcomes_list,
        "status": "open",
        "resolved_outcome": None,
        "quantities": [Decimal("0")] * len(outcomes_list),
    }
    
    return RedirectResponse(url=f"/admin?user={current_user}", status_code=303)


@app.post("/admin/market/{market_id}/resolve")
async def resolve_market(
    request: Request,
    market_id: int,
    resolved_outcome: int = Form(...),
    current_user: str = Form(...),
):
    """Resolve a market"""
    if not current_user or current_user not in users or not users[current_user].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    if market_id not in markets:
        raise HTTPException(status_code=404, detail="Market not found")
    
    market = markets[market_id]
    if resolved_outcome < 0 or resolved_outcome >= len(market["outcomes"]):
        raise HTTPException(status_code=400, detail="Invalid outcome")
    
    market["status"] = "resolved"
    market["resolved_outcome"] = resolved_outcome
    
    # Payout winners based on entry price
    # In a proper prediction market: Payout = Investment / Entry_Price
    # Example: Invest $10 at 10% (0.1) price → Payout = $10 / 0.1 = $100
    # This gives you proper odds-based payouts (10:1 in this case)
    for (username, m_id, outcome_idx), investment in list(investments.items()):
        if m_id == market_id and outcome_idx == resolved_outcome and investment > 0:
            if username in users:
                # Calculate weighted average entry price
                entry_data = entry_price_data[(username, m_id, outcome_idx)]
                if entry_data["total_investment"] > 0:
                    avg_entry_price = entry_data["total_price_weighted"] / entry_data["total_investment"]
                    # Payout = Investment / Entry_Price
                    # This gives proper odds-based returns
                    payout = investment / avg_entry_price
                    users[username]["balance"] += payout
    
    return RedirectResponse(url=f"/admin?user={current_user}", status_code=303)


@app.post("/admin/market/{market_id}/cancel")
async def cancel_market(
    request: Request,
    market_id: int,
    current_user: str = Form(...),
):
    """Cancel a market"""
    if not current_user or current_user not in users or not users[current_user].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    if market_id not in markets:
        raise HTTPException(status_code=404, detail="Market not found")
    
    markets[market_id]["status"] = "cancelled"
    
    return RedirectResponse(url=f"/admin?user={current_user}", status_code=303)


@app.post("/admin/user/{username}/balance")
async def adjust_balance(
    request: Request,
    username: str,
    new_balance: float = Form(...),
    current_user: str = Form(...),
):
    """Adjust user balance"""
    if not current_user or current_user not in users or not users[current_user].get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    if username not in users:
        raise HTTPException(status_code=404, detail="User not found")
    
    users[username]["balance"] = Decimal(str(new_balance))
    
    return RedirectResponse(url=f"/admin?user={current_user}", status_code=303)


# ============================================================================
# Seed Data
# ============================================================================

def seed_data():
    """Initialize seed data on startup"""
    global market_counter
    
    # Create admin
    users["admin"] = {
        "balance": Decimal("100"),
        "is_admin": True,
    }
    
    # Create 10 users
    for i in range(1, 11):
        username = f"user{i}"
        users[username] = {
            "balance": Decimal("10"),
            "is_admin": False,
        }
    
    # Create sample markets
    market_counter += 1
    markets[market_counter] = {
        "id": market_counter,
        "title": "Will it rain tomorrow?",
        "description": "A simple binary prediction market about weather.",
        "outcomes": ["Yes", "No"],
        "status": "open",
        "resolved_outcome": None,
        "quantities": [Decimal("0"), Decimal("0")],
    }
    
    market_counter += 1
    markets[market_counter] = {
        "id": market_counter,
        "title": "Which team will win the championship?",
        "description": "A multi-outcome market with three teams.",
        "outcomes": ["Team A", "Team B", "Team C"],
        "status": "open",
        "resolved_outcome": None,
        "quantities": [Decimal("0"), Decimal("0"), Decimal("0")],
    }
    
    # Seed some example trades
    # User1 buys $2 of "Yes" in market 1
    if "user1" in users and market_counter >= 2:
        market_id = 1
        outcome_idx = 0
        dollar_amount = Decimal("2")
        shares = buy_shares(market_id, outcome_idx, dollar_amount)
        users["user1"]["balance"] -= dollar_amount
        key = ("user1", market_id, outcome_idx)
        positions[key] += shares
        investments[key] += dollar_amount
        # Track entry price for seed data
        entry_price_data[key]["total_investment"] += dollar_amount
        entry_price_data[key]["total_price_weighted"] += dollar_amount * Decimal("0.5")  # Approximate 50/50 price


# Initialize on startup
@app.on_event("startup")
async def startup_event():
    seed_data()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

