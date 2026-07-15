from fastapi import FastAPI, APIRouter, HTTPException, Depends, status, Request
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import secrets
from pathlib import Path
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Optional, Any, Dict
import uuid
from datetime import datetime, timezone, timedelta
import jwt

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}. Check backend/.env or your shell environment.")
    return value


mongo_url = _required_env('MONGO_URL')
client = AsyncIOMotorClient(mongo_url)
db = client[_required_env('DB_NAME')]

JWT_SECRET = _required_env('JWT_SECRET')
ADMIN_USERNAME = _required_env('ADMIN_USERNAME')
ADMIN_PASSWORD = _required_env('ADMIN_PASSWORD')
JWT_ALG = "HS256"

app = FastAPI(title="Game On India API")
api_router = APIRouter(prefix="/api")


@app.get("/health")
async def health():
    return {"status": "ok"}


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- Auth ----------
class LoginIn(BaseModel):
    username: str
    password: str


def create_token(username: str) -> str:
    payload = {
        "sub": username,
        "role": "admin",
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


async def require_admin(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    token = auth[7:]
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        if payload.get("role") != "admin":
            raise HTTPException(status_code=401, detail="Not admin")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")


@api_router.post("/admin/login")
async def admin_login(data: LoginIn):
    u_ok = secrets.compare_digest(data.username, ADMIN_USERNAME)
    p_ok = secrets.compare_digest(data.password, ADMIN_PASSWORD)
    if not (u_ok and p_ok):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_token(data.username)
    return {"token": token, "username": data.username, "expires_in_days": 7}


@api_router.get("/admin/me")
async def admin_me(admin: dict = Depends(require_admin)):
    return {"username": admin.get("sub"), "role": admin.get("role")}


# ---------- Public Form Models ----------
class BookingCreate(BaseModel):
    name: str
    mobile: str
    email: EmailStr
    booking_type: str
    branch: str
    preferred_date: str
    preferred_time: str
    guests: int
    special_requirements: Optional[str] = ""


class FranchiseEnquiry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: EmailStr
    mobile: str
    city: str
    investment_range: str
    space_available: str
    message: Optional[str] = ""
    created_at: str = Field(default_factory=_iso_now)


class CareerApplication(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: EmailStr
    mobile: str
    position: str
    branch: str
    experience: str
    resume_url: Optional[str] = ""
    cover_letter: Optional[str] = ""
    created_at: str = Field(default_factory=_iso_now)


class ContactMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: EmailStr
    mobile: Optional[str] = ""
    subject: str
    message: str
    created_at: str = Field(default_factory=_iso_now)


class NotifySignup(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: EmailStr
    upcoming_store: str
    created_at: str = Field(default_factory=_iso_now)


class NewsletterSignup(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: EmailStr
    created_at: str = Field(default_factory=_iso_now)



# ---------- Admin submissions: update status ----------
class SubmissionStatusUpdate(BaseModel):
    status: str


# 1. New model
class GalleryEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    url: str
    category: str = "Game Zone"
    branch_slug: Optional[str] = ""
    caption: Optional[str] = ""
    created_at: str = Field(default_factory=_iso_now)
SUBMISSION_COLLECTION_MAP = {
    "bookings": "bookings",
    "franchise": "franchise_enquiries",
    "careers": "career_applications",
    "contact": "contact_messages",
    "notify": "notify_signups",
    "newsletter": "newsletter_signups",
}


@api_router.put("/admin/submissions/{kind}/{item_id}")
async def admin_update_submission_status(
    kind: str,
    item_id: str,
    body: SubmissionStatusUpdate,
    admin: dict = Depends(require_admin),
):
    coll = SUBMISSION_COLLECTION_MAP.get(kind)
    if not coll:
        raise HTTPException(status_code=404, detail="Unknown submission type")
    result = await db[coll].update_one(
        {"id": item_id}, {"$set": {"status": body.status}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Not found")
    doc = await db[coll].find_one({"id": item_id})
    return _clean(doc)

# ---------- Seed Data ----------
SEED_BRANCHES = [
    {
        "id": str(uuid.uuid4()),
        "slug": "jalandhar",
        "name": "Game On India — Jalandhar",
        "city": "Jalandhar",
        "state": "Punjab",
        "address": "Namdev Chowk, Above Zudio, Civil Lines, Sehdev Market, Jalandhar, Punjab 144001",
        "phone": "+91 77106 61100",
        "whatsapp": "917710661100",
        "email": "gameonjalandhar@gmail.com",
        "timings": {"open": "11:00", "close": "23:00"},
        "map_query": "Namdev Chowk Civil Lines Jalandhar",
        "parking": "Street & nearby paid parking available",
        "facilities": ["VR Zone", "Bowling", "Arcade Floor", "Kids Play Area", "Cafe & Snack Bar", "Private Party Rooms", "Wheelchair Access"],
        "hero_image": "https://images.unsplash.com/photo-1558271697-dd9f331ca8b3?crop=entropy&cs=srgb&fm=jpg&q=85&w=1600",
        "gallery": [
            "https://images.unsplash.com/photo-1511512578047-dfb367046420?w=1200&q=80",
            "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?w=1200",
            "https://images.pexels.com/photos/7773729/pexels-photo-7773729.jpeg?w=1200"
        ],
        "featured_games": ["arcade", "vr", "bowling", "claw"]
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "amritsar",
        "name": "Game On India — Amritsar",
        "city": "Amritsar",
        "state": "Punjab",
        "address": "54-55, Gumtala Sub Urban, D-Block, Ranjit Avenue, Amritsar, Punjab 143001",
        "phone": "+91 75086 61100",
        "whatsapp": "917508661100",
        "email": "gameonamritsar@gmail.com",
        "timings": {"open": "11:00", "close": "23:00"},
        "map_query": "Ranjit Avenue D Block Amritsar",
        "parking": "On-site + surface parking",
        "facilities": ["VR Arena", "Racing Simulators", "Redemption Games", "Kids Rides", "Cafe", "Party Rooms"],
        "hero_image": "https://images.unsplash.com/photo-1546443046-ed1ce6ffd1ab?crop=entropy&cs=srgb&fm=jpg&q=85&w=1600",
        "gallery": [
            "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?w=1200",
            "https://images.unsplash.com/photo-1553190920-a9c7432283e6?w=1200&q=80",
            "https://images.unsplash.com/photo-1558271697-dd9f331ca8b3?w=1200&q=80"
        ],
        "featured_games": ["vr", "racing", "arcade", "basketball"]
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "zirakpur",
        "name": "Game On India — Zirakpur",
        "city": "Zirakpur",
        "state": "Punjab",
        "address": "Lower Ground Floor, Orbit Signature Walk, VIP Rd, Zirakpur, Punjab 140603",
        "phone": "+91 91676 61100",
        "whatsapp": "919167661100",
        "email": "gameonzirakpur@gmail.com",
        "timings": {"open": "12:00", "close": "23:30"},
        "map_query": "Orbit Signature Walk VIP Road Zirakpur",
        "parking": "Free surface + tower parking",
        "facilities": ["Bowling Alley", "VR Zone", "Arcade Floor", "Air Hockey", "Kids Play", "Restaurant", "Birthday Rooms"],
        "hero_image": "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?w=1600",
        "gallery": [
            "https://images.unsplash.com/photo-1553190920-a9c7432283e6?w=1200&q=80",
            "https://images.pexels.com/photos/7773729/pexels-photo-7773729.jpeg?w=1200",
            "https://images.unsplash.com/photo-1511512578047-dfb367046420?w=1200&q=80"
        ],
        "featured_games": ["bowling", "vr", "arcade", "air-hockey"]
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "pune",
        "name": "Game On India — Pune",
        "city": "Pune",
        "state": "Maharashtra",
        "address": "Tribeca Highstreet, NIBM Post Office Rd, Autadwadi Handewadi, Kondhwa, Pune, Maharashtra 411060",
        "phone": "+91 84376 61100",
        "whatsapp": "918437661100",
        "email": "gameonpune@gmail.com",
        "timings": {"open": "11:00", "close": "00:00"},
        "map_query": "Tribeca Highstreet NIBM Kondhwa Pune",
        "parking": "Valet + mall parking",
        "facilities": ["VR Arena", "Bowling", "Arcade", "Racing", "Basketball", "Kids Rides", "Premium Cafe", "Corporate Event Hall"],
        "hero_image": "https://images.unsplash.com/photo-1563089145-599997674d42?w=1600&q=85",
        "gallery": [
            "https://images.pexels.com/photos/7773729/pexels-photo-7773729.jpeg?w=1200",
            "https://images.unsplash.com/photo-1553190920-a9c7432283e6?w=1200&q=80",
            "https://images.pexels.com/photos/29506612/pexels-photo-29506612.jpeg?w=1200"
        ],
        "featured_games": ["vr", "racing", "bowling", "basketball", "arcade", "claw"]
    }
]

SEED_GAMES = [
    {"id": str(uuid.uuid4()), "slug": "vr", "name": "VR Arena", "category": "VR Games", "image": "https://images.pexels.com/photos/7773729/pexels-photo-7773729.jpeg?w=1200", "min_age": 10, "difficulty": "Medium", "credits": 200, "description": "Step into other worlds with our next-gen wireless VR rigs.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "arcade", "name": "Classic Arcade", "category": "Arcade Games", "image": "https://images.unsplash.com/photo-1511512578047-dfb367046420?w=1200&q=80", "min_age": 6, "difficulty": "Easy", "credits": 40, "description": "60+ retro and modern arcade cabinets.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "bowling", "name": "10-Pin Bowling", "category": "Bowling", "image": "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?w=1200", "min_age": 5, "difficulty": "Easy", "credits": 300, "description": "Glow-in-the-dark bowling lanes with premium equipment.", "branches": ["jalandhar", "zirakpur", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "racing", "name": "Racing Simulators", "category": "Racing Games", "image": "https://images.unsplash.com/photo-1558271697-dd9f331ca8b3?w=1200&q=80", "min_age": 8, "difficulty": "Hard", "credits": 150, "description": "Motion-based racing with force feedback.", "branches": ["amritsar", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "claw", "name": "Claw Machines", "category": "Claw Machines", "image": "https://images.unsplash.com/photo-1546443046-ed1ce6ffd1ab?w=1200&q=80", "min_age": 4, "difficulty": "Easy", "credits": 30, "description": "Win plushies, gadgets, and surprises.", "branches": ["jalandhar", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "basketball", "name": "Basketball Shootout", "category": "Basketball", "image": "https://images.pexels.com/photos/29506612/pexels-photo-29506612.jpeg?w=1200", "min_age": 8, "difficulty": "Medium", "credits": 50, "description": "Fast-paced hoops with digital scoring.", "branches": ["amritsar", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "air-hockey", "name": "Air Hockey", "category": "Air Hockey", "image": "https://images.unsplash.com/photo-1553190920-a9c7432283e6?w=1200&q=80", "min_age": 6, "difficulty": "Easy", "credits": 60, "description": "Classic 2-player showdown.", "branches": ["zirakpur"]},
    {"id": str(uuid.uuid4()), "slug": "kids-rides", "name": "Kids Rides", "category": "Kids Rides", "image": "https://images.unsplash.com/photo-1563089145-599997674d42?w=1200&q=80", "min_age": 2, "difficulty": "Easy", "credits": 40, "description": "Safe, colorful rides for little champions.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"]},
    {"id": str(uuid.uuid4()), "slug": "redemption", "name": "Redemption Games", "category": "Redemption Games", "image": "https://images.unsplash.com/photo-1511512578047-dfb367046420?w=1200&q=80", "min_age": 5, "difficulty": "Easy", "credits": 50, "description": "Win tickets, redeem epic prizes.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"]},
]

SEED_OFFERS = [
    {"id": str(uuid.uuid4()), "slug": "weekday-happy-hours", "title": "Weekday Happy Hours", "description": "Flat 40% off on all game credits, Mon–Thu 12PM–5PM.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"], "valid_till": "2026-12-31", "tag": "Weekday"},
    {"id": str(uuid.uuid4()), "slug": "birthday-bonanza", "title": "Birthday Bonanza", "description": "Free cake + 300 bonus credits with any group booking.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"], "valid_till": "2026-12-31", "tag": "Party"},
    {"id": str(uuid.uuid4()), "slug": "student-combo", "title": "Student Combo", "description": "Show your student ID and get 25% off + a free soft drink.", "branches": ["jalandhar", "amritsar", "pune"], "valid_till": "2026-06-30", "tag": "Student"},
    {"id": str(uuid.uuid4()), "slug": "festive-fiesta", "title": "Festive Fiesta", "description": "Buy 1000 credits, get 500 free during festive weekends.", "branches": ["zirakpur", "pune"], "valid_till": "2026-04-30", "tag": "Festival"},
    {"id": str(uuid.uuid4()), "slug": "membership-launch", "title": "Membership Launch Offer", "description": "Join Game On Club — first year free with any Rs.5000+ recharge.", "branches": ["jalandhar", "amritsar", "zirakpur", "pune"], "valid_till": "2026-12-31", "tag": "Membership"},
    {"id": str(uuid.uuid4()), "slug": "corporate-friday", "title": "Corporate Friday", "description": "Team of 15+? Get 30% off + private lounge on Fridays.", "branches": ["pune", "zirakpur"], "valid_till": "2026-12-31", "tag": "Corporate"},
]

SEED_CARD_OFFERS = []
for slug in ["jalandhar", "amritsar", "zirakpur", "pune"]:
    SEED_CARD_OFFERS.extend([
        {"id": str(uuid.uuid4()), "branch_slug": slug, "card_value": 500, "points": 500, "bonus_note": "Starter recharge", "order": 1},
        {"id": str(uuid.uuid4()), "branch_slug": slug, "card_value": 1000, "points": 1000, "bonus_note": "", "order": 2},
        {"id": str(uuid.uuid4()), "branch_slug": slug, "card_value": 2000, "points": 2500, "bonus_note": "500 bonus points", "order": 3},
        {"id": str(uuid.uuid4()), "branch_slug": slug, "card_value": 5000, "points": 7000, "bonus_note": "2000 bonus points • Best value", "order": 4},
    ])

SEED_UPCOMING = [
    {"id": str(uuid.uuid4()), "slug": "ludhiana", "name": "Game On India — Ludhiana", "city": "Ludhiana", "state": "Punjab", "expected": "Q2 2026", "progress": 75, "image": "https://images.unsplash.com/photo-1511512578047-dfb367046420?w=1200&q=80"},
    {"id": str(uuid.uuid4()), "slug": "chandigarh", "name": "Game On India — Chandigarh", "city": "Chandigarh", "state": "Chandigarh", "expected": "Q3 2026", "progress": 45, "image": "https://images.unsplash.com/photo-1546443046-ed1ce6ffd1ab?w=1200&q=80"},
    {"id": str(uuid.uuid4()), "slug": "delhi-ncr", "name": "Game On India — Delhi NCR", "city": "Gurugram", "state": "Haryana", "expected": "Q4 2026", "progress": 20, "image": "https://images.pexels.com/photos/29506612/pexels-photo-29506612.jpeg?w=1200"},
    {"id": str(uuid.uuid4()), "slug": "mumbai", "name": "Game On India — Mumbai", "city": "Mumbai", "state": "Maharashtra", "expected": "Q1 2027", "progress": 10, "image": "https://images.unsplash.com/photo-1563089145-599997674d42?w=1200&q=80"},
]

SEED_TESTIMONIALS = [
    {"id": str(uuid.uuid4()), "name": "Aarav Sharma", "city": "Pune", "rating": 5, "text": "Best birthday ever! The VR Arena blew my kid's mind. Staff was next-level.", "avatar": "AS"},
    {"id": str(uuid.uuid4()), "name": "Priya Kaur", "city": "Jalandhar", "rating": 5, "text": "Booked a corporate offsite for 40 people. Smooth end-to-end. Highly recommend.", "avatar": "PK"},
    {"id": str(uuid.uuid4()), "name": "Rohit Verma", "city": "Zirakpur", "rating": 4, "text": "Bowling lanes are premium, food is great. Weekend crowd but worth it.", "avatar": "RV"},
    {"id": str(uuid.uuid4()), "name": "Simran Bedi", "city": "Amritsar", "rating": 5, "text": "Racing sims are insane. My son didn't want to leave.", "avatar": "SB"},
    {"id": str(uuid.uuid4()), "name": "Karan Malhotra", "city": "Pune", "rating": 5, "text": "The Platinum experience is a steal. Party host handled everything.", "avatar": "KM"},
    {"id": str(uuid.uuid4()), "name": "Neha Gupta", "city": "Jalandhar", "rating": 5, "text": "Cleanest game zone I've been to. Kids area is super safe.", "avatar": "NG"},
]
# =========================================================================
# BLOG POSTS — additions to server.py
# Drop each block into the matching section of your existing file.
# =========================================================================


# ---------- 1. Add this near your other Pydantic models (BookingCreate, etc.) ----------

class BlogPost(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    slug: str
    title: str
    excerpt: str
    content: str  # HTML string, rendered via dangerouslySetInnerHTML on the frontend
    image: str
    category: str
    branch_slug: Optional[str] = ""
    published: bool = True
    date: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    created_at: str = Field(default_factory=_iso_now)
    updated_at: str = Field(default_factory=_iso_now)


# ---------- 2. Add this to your SEED_ data section, alongside SEED_TESTIMONIALS etc. ----------
# These are the 4 real posts already written — seeding them means your blog
# isn't empty on first launch, and your admin can add more from here on.

SEED_BLOG_POSTS = [
    {
        "id": str(uuid.uuid4()),
        "slug": "best-birthday-party-places-jalandhar",
        "title": "Best Birthday Party Places in Jalandhar (2026 Guide)",
        "excerpt": "Planning a birthday in Jalandhar? Here's what actually matters when choosing a venue — and why arcade-and-VR parties are winning over traditional banquet halls.",
        "image": "https://images.unsplash.com/photo-1546443046-ed1ce6ffd1ab?crop=entropy&cs=srgb&fm=jpg&q=85&w=1200",
        "category": "Party Guides",
        "branch_slug": "jalandhar",
        "published": True,
        "date": "2026-06-12",
        "content": "<p>If you're searching for birthday party places in Jalandhar, you've probably noticed the same handful of banquet halls showing up everywhere — and you've probably also noticed how similar they all feel.</p><p>Here's what's actually changed: parents are increasingly choosing entertainment-first venues over decoration-first ones. A birthday where guests played VR, bowled a few frames, and raced go-karts sticks in memory far more than a themed backdrop.</p><h2>What to actually look for in a venue</h2><p><strong>Age-range coverage.</strong> Guest lists rarely skew to one age group. <strong>A dedicated party host.</strong> The biggest stress-reducer isn't the venue — it's not having to run the event yourself. <strong>Transparent pricing.</strong> Ask for a full breakdown before booking anywhere.</p><h2>Why Jalandhar families are choosing Game On</h2><p>At <a href=\"/branches/jalandhar\">Game On India's Jalandhar branch</a>, packages are built around exactly this — arcade, VR, and bowling that keeps every age group occupied, with a dedicated host handling the flow of the event.</p>",
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "vr-gaming-zone-amritsar-what-to-expect",
        "title": "VR Gaming Zone in Amritsar — What to Expect on Your First Visit",
        "excerpt": "From motion sickness myths to picking the right VR experience for your group, here's a genuinely useful first-timer's guide.",
        "image": "https://images.pexels.com/photos/7773729/pexels-photo-7773729.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940",
        "category": "Games",
        "branch_slug": "amritsar",
        "published": True,
        "date": "2026-05-28",
        "content": "<p>Virtual reality has a reputation problem — most people's mental image is still shaped by clunky demos from a decade ago.</p><h2>The headsets are lighter than you think</h2><p>Modern headsets are significantly lighter than early consumer versions. Sessions typically run 8-15 minutes — short enough that comfort is rarely an issue.</p><h2>Will I get motion sick?</h2><p>It depends on the experience, not on you. Fast, unpredictable movement affects a small percentage of people; slower, guided experiences rarely cause discomfort.</p><h2>What age is VR suitable for?</h2><p>Most attractions require roughly 8-10+, mainly due to headset sizing. Adults of any age can typically use VR without issue.</p><p>Visit <a href=\"/branches/amritsar\">Game On India's Amritsar branch</a> — weekday visits mean shorter queues for popular experiences.</p>",
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "corporate-team-outing-zirakpur",
        "title": "Planning a Corporate Team Outing in Zirakpur? Start Here",
        "excerpt": "Bowling tournaments, VR challenges, and group arcade credits — how to structure a team event your colleagues will actually enjoy.",
        "image": "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940",
        "category": "Corporate Events",
        "branch_slug": "zirakpur",
        "published": True,
        "date": "2026-05-10",
        "content": "<p>Most corporate team outings are built around activities that sound good in a planning email but land flat in practice.</p><h2>Why arcade/bowling works better</h2><p>Bowling and arcade games naturally create small, mixed teams — people who don't normally interact end up on the same team by default, without a forced icebreaker.</p><h2>Structuring the day</h2><p><strong>Team size and format:</strong> lanes typically hold 4-6 people. <strong>Food timing:</strong> a proper break halfway through keeps energy up. <strong>A clear end point:</strong> awards or a final group activity gives the day a satisfying finish.</p><p>Reach out to <a href=\"/branches/zirakpur\">Game On India's Zirakpur branch</a> with your group size and preferred date.</p>",
    },
    {
        "id": str(uuid.uuid4()),
        "slug": "bowling-pune-what-to-know",
        "title": "Bowling in Pune: Everything You Need to Know Before You Play",
        "excerpt": "Shoe sizing, scoring basics, and how to actually improve your game — a practical guide for first-timers.",
        "image": "https://images.pexels.com/photos/9821845/pexels-photo-9821845.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940",
        "category": "Games",
        "branch_slug": "pune",
        "published": True,
        "date": "2026-04-22",
        "content": "<p>Bowling is one of those activities everyone thinks they know how to do until they're standing at the lane.</p><h2>Shoes are non-negotiable</h2><p>Bowling shoes have a smooth sole for the approach and slide — regular sneakers throw off your motion entirely.</p><h2>Scoring, simplified</h2><p>Modern lanes score automatically. A strike is worth 10 plus your next two balls; a spare is worth 10 plus your next one ball.</p><h2>A few things that actually help</h2><p><strong>Pick a comfortable ball weight, not a heavy one.</strong> <strong>Aim for the arrows, not the pins.</strong> <strong>Consistency beats power.</strong></p><p>Book a lane at <a href=\"/branches/pune\">Game On India's Pune branch</a> — weekend evenings get busy, so arrive earlier for shorter waits.</p>",
    },
]


# ---------- 3. Add this line inside your seed_all() startup function ----------
#   await _seed_if_empty("blog_posts", SEED_BLOG_POSTS)


# ---------- 4. Add "blog_posts" to your existing set ----------
#   ALLOWED_ADMIN_COLLECTIONS = {"branches", "games", "offers", "card_offers",
#                                  "upcoming_stores", "testimonials", "blog_posts"}
# That's it — this alone gives your admin full create/edit/delete on blog
# posts through your existing generic /admin/{collection} routes, with no
# new admin endpoints needed.


# ---------- 5. Public read endpoints — add near your other public GET routes ----------

@api_router.get("/blog-posts")
async def get_blog_posts(category: Optional[str] = None, branch: Optional[str] = None):
    q = {"published": True}
    if category and category != "All":
        q["category"] = {"$regex": f"^{category}$", "$options": "i"}
    if branch:
        q["branch_slug"] = branch
    docs = await db.blog_posts.find(q).sort("date", -1).to_list(200)
    return _clean_list(docs)


@api_router.get("/blog-posts/{slug}")
async def get_blog_post(slug: str):
    doc = await db.blog_posts.find_one({"slug": slug, "published": True})
    if not doc:
        raise HTTPException(status_code=404, detail="Post not found")
    return _clean(doc)

SEED_CONTACT_INFO = {
    "id": "global",
    "hq_address": "Namdev Chowk, Civil Lines, Jalandhar, Punjab 144001",
    "hq_phone": "+91 77106 61100",
    "hq_email": "hello@gameonindia.in",
    "whatsapp_number": "917710661100",
    "instagram": "https://instagram.com/gameonindia",
    "facebook": "https://facebook.com/gameonindia",
    "youtube": "https://youtube.com/@gameonindia",
    "seo_title": "Game On India — Premium Family Entertainment Center",
    "seo_description": "India's fastest-growing FEC. Arcade, VR, bowling, kids rides, parties across Jalandhar, Amritsar, Zirakpur, Pune.",
    "seo_keywords": "game zone, arcade, VR, bowling, birthday party, kids play area, Jalandhar, Amritsar, Zirakpur, Pune, family entertainment center, FEC",
}

FAQS = [
    {"q": "Do I need to book in advance?", "a": "Walk-ins are welcome, but weekends & holidays fill up fast — we recommend booking online for parties and groups of 6+."},
    {"q": "What is the minimum age?", "a": "All ages welcome. Certain games have minimum age limits (mentioned on each game card) and kids under 8 need a guardian."},
    # {"q": "Do you offer refunds on credits?", "a": "Unused game credits stay valid for 90 days. Refunds are provided in case of ride/game downtime."},
    {
  "q": "Are game cards refundable or transferable?",
  "a": "No. All game cards and their credits are strictly non-refundable and non-transferable. Once purchased, they cannot be exchanged, refunded, or transferred."
},
    {"q": "Is outside food allowed?", "a": "Outside food is not allowed, but our cafe has a wide menu including vegetarian, Jain, and kids options."},
    {"q": "Do you have wheelchair access?", "a": "Yes — all our branches are fully wheelchair accessible with elevators and ramps."},
]


async def _seed_if_empty(coll: str, seed_data: list):
    count = await db[coll].count_documents({})
    if count == 0 and seed_data:
        await db[coll].insert_many([dict(x) for x in seed_data])
        logger.info(f"Seeded {len(seed_data)} into {coll}")


@app.on_event("startup")
async def seed_all():
    await _seed_if_empty("branches", SEED_BRANCHES)
    await _seed_if_empty("games", SEED_GAMES)
    await _seed_if_empty("offers", SEED_OFFERS)
    await _seed_if_empty("card_offers", SEED_CARD_OFFERS)
    await _seed_if_empty("upcoming_stores", SEED_UPCOMING)
    await _seed_if_empty("testimonials", SEED_TESTIMONIALS)
    await _seed_if_empty("blog_posts", SEED_BLOG_POSTS)
    # Contact info is single-doc
    existing = await db.contact_info.find_one({"id": "global"})
    if not existing:
        await db.contact_info.insert_one(dict(SEED_CONTACT_INFO))
        logger.info("Seeded contact_info")


def _clean(doc: dict) -> dict:
    if not doc:
        return doc
    doc.pop("_id", None)
    return doc


def _clean_list(docs: list) -> list:
    return [_clean(d) for d in docs]


# ---------- Public GET ----------
@api_router.get("/")
async def root():
    return {"message": "Game On India API", "status": "ok"}


@api_router.get("/branches")
async def get_branches():
    docs = await db.branches.find({}).to_list(100)
    return _clean_list(docs)


@api_router.get("/branches/{slug}")
async def get_branch(slug: str):
    branch = await db.branches.find_one({"slug": slug})
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found")
    branch = _clean(branch)
    games = await db.games.find({"branches": slug}).to_list(100)
    offers = await db.offers.find({"branches": slug}).to_list(100)
    card_offers = await db.card_offers.find({"branch_slug": slug}).sort("order", 1).to_list(100)
    testimonials = await db.testimonials.find({"city": {"$regex": f"^{branch['city']}$", "$options": "i"}}).to_list(100)
    branch["games"] = _clean_list(games)
    branch["offers"] = _clean_list(offers)
    branch["card_offers"] = _clean_list(card_offers)
    branch["testimonials"] = _clean_list(testimonials)
    branch["faqs"] = FAQS
    return branch


@api_router.get("/games")
async def get_games(branch: Optional[str] = None, category: Optional[str] = None):
    q = {}
    if branch:
        q["branches"] = branch
    if category:
        q["category"] = {"$regex": f"^{category}$", "$options": "i"}
    docs = await db.games.find(q).to_list(200)
    return _clean_list(docs)


@api_router.get("/offers")
async def get_offers(branch: Optional[str] = None):
    q = {"branches": branch} if branch else {}
    docs = await db.offers.find(q).to_list(200)
    return _clean_list(docs)


@api_router.get("/card-offers")
async def get_card_offers(branch: Optional[str] = None):
    q = {"branch_slug": branch} if branch else {}
    docs = await db.card_offers.find(q).sort("order", 1).to_list(200)
    return _clean_list(docs)


@api_router.get("/upcoming-stores")
async def get_upcoming():
    docs = await db.upcoming_stores.find({}).to_list(100)
    return _clean_list(docs)


@api_router.get("/testimonials")
async def get_testimonials():
    docs = await db.testimonials.find({}).to_list(200)
    return _clean_list(docs)


@api_router.get("/contact-info")
async def get_contact_info():
    doc = await db.contact_info.find_one({"id": "global"})
    return _clean(doc) if doc else {}


# ---------- Public POST (forms) ----------
@api_router.post("/bookings", status_code=status.HTTP_201_CREATED)
async def create_booking(payload: BookingCreate):
    doc = payload.model_dump()
    doc["id"] = str(uuid.uuid4())
    doc["status"] = "pending"
    doc["created_at"] = _iso_now()
    await db.bookings.insert_one(doc)
    logger.info(f"New booking: {doc['id']} — {doc['name']} ({doc['branch']})")
    return {"success": True, "booking_id": doc["id"], "message": "Booking received. Our team will confirm within 2 hours."}


@api_router.post("/franchise-enquiries", status_code=status.HTTP_201_CREATED)
async def create_franchise(payload: FranchiseEnquiry):
    await db.franchise_enquiries.insert_one(payload.model_dump())
    return {"success": True, "id": payload.id}


@api_router.post("/careers", status_code=status.HTTP_201_CREATED)
async def create_career_app(payload: CareerApplication):
    await db.career_applications.insert_one(payload.model_dump())
    return {"success": True, "id": payload.id}


@api_router.post("/contact", status_code=status.HTTP_201_CREATED)
async def create_contact(payload: ContactMessage):
    await db.contact_messages.insert_one(payload.model_dump())
    return {"success": True, "id": payload.id}


@api_router.post("/notify-me", status_code=status.HTTP_201_CREATED)
async def notify_signup(payload: NotifySignup):
    await db.notify_signups.insert_one(payload.model_dump())
    return {"success": True, "id": payload.id}


@api_router.post("/newsletter", status_code=status.HTTP_201_CREATED)
async def newsletter(payload: NewsletterSignup):
    await db.newsletter_signups.insert_one(payload.model_dump())
    return {"success": True, "id": payload.id}


# ---------- Admin CRUD (generic per collection) ----------
ALLOWED_ADMIN_COLLECTIONS = {"branches", "games", "offers", "card_offers", "upcoming_stores", "testimonials","blog_posts", "gallery_images"}


@api_router.get("/gallery-images")
async def get_gallery_images(category: Optional[str] = None, branch: Optional[str] = None):
    q = {}
    if category and category != "All":
        q["category"] = {"$regex": f"^{category}$", "$options": "i"}
    if branch:
        q["branch_slug"] = branch
    docs = await db.gallery_images.find(q).sort("created_at", -1).to_list(500)
    return _clean_list(docs)
@api_router.get("/admin/{collection}")
async def admin_list(collection: str, admin: dict = Depends(require_admin)):
    if collection not in ALLOWED_ADMIN_COLLECTIONS:
        raise HTTPException(status_code=404, detail="Unknown collection")
    docs = await db[collection].find({}).to_list(500)
    return _clean_list(docs)


@api_router.post("/admin/{collection}", status_code=201)
async def admin_create(collection: str, body: Dict[str, Any], admin: dict = Depends(require_admin)):
    if collection not in ALLOWED_ADMIN_COLLECTIONS:
        raise HTTPException(status_code=404, detail="Unknown collection")
    if "id" not in body or not body["id"]:
        body["id"] = str(uuid.uuid4())
    body.pop("_id", None)
    await db[collection].insert_one(dict(body))
    return _clean(body)


@api_router.put("/admin/{collection}/{item_id}")
async def admin_update(collection: str, item_id: str, body: Dict[str, Any], admin: dict = Depends(require_admin)):
    if collection not in ALLOWED_ADMIN_COLLECTIONS:
        raise HTTPException(status_code=404, detail="Unknown collection")
    body.pop("_id", None)
    body["id"] = item_id
    result = await db[collection].update_one({"id": item_id}, {"$set": body})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Not found")
    doc = await db[collection].find_one({"id": item_id})
    return _clean(doc)


@api_router.delete("/admin/{collection}/{item_id}")
async def admin_delete(collection: str, item_id: str, admin: dict = Depends(require_admin)):
    if collection not in ALLOWED_ADMIN_COLLECTIONS:
        raise HTTPException(status_code=404, detail="Unknown collection")
    result = await db[collection].delete_one({"id": item_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Not found")
    return {"success": True}


@api_router.put("/admin/contact-info")
async def admin_update_contact(body: Dict[str, Any], admin: dict = Depends(require_admin)):
    body.pop("_id", None)
    body["id"] = "global"
    await db.contact_info.update_one({"id": "global"}, {"$set": body}, upsert=True)
    doc = await db.contact_info.find_one({"id": "global"})
    return _clean(doc)


# ---------- Admin submissions viewer (read-only) ----------
@api_router.get("/admin/submissions/{kind}")
async def admin_submissions(kind: str, admin: dict = Depends(require_admin)):
    mapping = {
        "bookings": "bookings",
        "franchise": "franchise_enquiries",
        "careers": "career_applications",
        "contact": "contact_messages",
        "notify": "notify_signups",
        "newsletter": "newsletter_signups",
    }
    coll = mapping.get(kind)
    if not coll:
        raise HTTPException(status_code=404, detail="Unknown submission type")
    docs = await db[coll].find({}).sort("created_at", -1).to_list(500)
    return _clean_list(docs)


app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=False)
