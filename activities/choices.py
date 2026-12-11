"""Stable preference keys shared by profiles, activities and (later) ml/.

Keys are machine-friendly and never change: interests use Activity Category
slugs, so the picker and the activity category list always mean the same thing.
Display labels live here too, so no other module needs to repeat them.
"""

# Key = Category.slug. "movies" is added by activities/migrations/0003.
INTERESTS = [
    ("movies", "Movies & Film"),
    ("outdoors-adventure", "Outdoors & Adventure"),
    ("food-drinks", "Food & Drinks"),
    ("sports-fitness", "Sports & Fitness"),
    ("games-hangouts", "Games & Hangouts"),
    ("arts-culture", "Arts & Culture"),
    ("music-events", "Music & Events"),
    ("study-learning", "Study & Learning"),
    ("travel-road-trips", "Travel & Road Trips"),
    ("volunteering", "Volunteering"),
    ("other", "Other"),
]

BUDGET_CHOICES = [
    ("budget_low", "Low · up to ₱300 per person"),
    ("budget_medium", "Medium · ₱301–₱800 per person"),
    ("budget_high", "High · ₱801+ per person"),
]

DAYS = [
    ("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"),
    ("thu", "Thursday"), ("fri", "Friday"), ("sat", "Saturday"), ("sun", "Sunday"),
]

SLOTS = [("morning", "Morning"), ("afternoon", "Afternoon"), ("evening", "Evening")]

AVAILABILITY_CHOICES = [
    (f"{day}_{slot}", f"{day_label} {slot_label}")
    for day, day_label in DAYS for slot, slot_label in SLOTS
]

GROUP_SIZE_CHOICES = [
    ("size_small", "Small · 2–4 people"),
    ("size_medium", "Medium · 5–8 people"),
    ("size_large", "Large · 9+ people"),
]

SETTING_CHOICES = [
    ("indoor", "Indoor"),
    ("outdoor", "Outdoor"),
    ("both", "Both"),
]

# Tuple views for callers that only need the keys (for example ml/).
INTEREST_KEYS = tuple(key for key, _ in INTERESTS)
BUDGET_KEYS = tuple(key for key, _ in BUDGET_CHOICES)
AVAILABILITY_KEYS = tuple(key for key, _ in AVAILABILITY_CHOICES)
GROUP_SIZE_KEYS = tuple(key for key, _ in GROUP_SIZE_CHOICES)
