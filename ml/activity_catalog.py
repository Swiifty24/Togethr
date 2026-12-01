"""Small catalog of ~30 activity types used by the recommender.

Keys reuse activities.choices (category, budget, group_size, day/slot) so the ML
layer and the web app always speak the same stable vocabulary.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from activities.choices import (  # noqa: E402
    AVAILABILITY_KEYS,
    BUDGET_KEYS,
    GROUP_SIZE_KEYS,
    INTEREST_KEYS,
)

# Stable keys re-exported for ml/ consumers.
__all__ = ["ACTIVITY_TYPES", "ACTIVITY_NAMES", "INTEREST_KEYS", "BUDGET_KEYS",
           "GROUP_SIZE_KEYS", "AVAILABILITY_KEYS"]

MON_TO_SUN = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]
WEEKEND = ["sat", "sun"]

# name, category (interest key), budget, group_size, indoor_outdoor, best_days, best_times
ACTIVITY_TYPES = [
    {"name": "Movie Night", "category": "movies", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": ["fri", "sat", "sun"], "best_times": ["evening"]},
    {"name": "Board Games Night", "category": "games-hangouts", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": MON_TO_SUN, "best_times": ["afternoon", "evening"]},
    {"name": "Breakfast Club", "category": "food-drinks", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "Coffee & Chat", "category": "food-drinks", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": WEEKDAYS, "best_times": ["morning", "afternoon"]},
    {"name": "Street Food Crawl", "category": "food-drinks", "budget": "budget_low", "group_size": "size_medium",
     "indoor_outdoor": "outdoor", "best_days": ["fri", "sat"], "best_times": ["evening"]},
    {"name": "Cooking Together", "category": "food-drinks", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": WEEKEND, "best_times": ["afternoon"]},
    {"name": "Hiking Trip", "category": "outdoors-adventure", "budget": "budget_low", "group_size": "size_medium",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "Park Picnic", "category": "outdoors-adventure", "budget": "budget_low", "group_size": "size_medium",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["afternoon"]},
    {"name": "Cycling Route", "category": "sports-fitness", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "Morning Run", "category": "sports-fitness", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "outdoor", "best_days": ["mon", "tue", "thu", "sat"], "best_times": ["morning"]},
    {"name": "Badminton Session", "category": "sports-fitness", "budget": "budget_low", "group_size": "size_medium",
     "indoor_outdoor": "indoor", "best_days": ["mon", "wed", "fri"], "best_times": ["evening"]},
    {"name": "Basketball Pickup", "category": "sports-fitness", "budget": "budget_low", "group_size": "size_large",
     "indoor_outdoor": "outdoor", "best_days": ["tue", "thu", "sat"], "best_times": ["afternoon"]},
    {"name": "Yoga Class", "category": "sports-fitness", "budget": "budget_medium", "group_size": "size_medium",
     "indoor_outdoor": "indoor", "best_days": ["mon", "wed", "fri"], "best_times": ["morning", "evening"]},
    {"name": "Study Group", "category": "study-learning", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": WEEKDAYS, "best_times": ["evening"]},
    {"name": "Library Reading Hour", "category": "study-learning", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": ["tue", "thu", "sun"], "best_times": ["afternoon"]},
    {"name": "Coding Workshop", "category": "study-learning", "budget": "budget_medium", "group_size": "size_medium",
     "indoor_outdoor": "indoor", "best_days": ["sat"], "best_times": ["morning"]},
    {"name": "Museum Visit", "category": "arts-culture", "budget": "budget_medium", "group_size": "size_medium",
     "indoor_outdoor": "indoor", "best_days": WEEKEND, "best_times": ["afternoon"]},
    {"name": "Art Workshop", "category": "arts-culture", "budget": "budget_medium", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": ["sat"], "best_times": ["afternoon"]},
    {"name": "Gallery Walk", "category": "arts-culture", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": ["fri", "sat"], "best_times": ["evening"]},
    {"name": "Photo Walk", "category": "arts-culture", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "outdoor", "best_days": ["sat", "sun"], "best_times": ["afternoon"]},
    {"name": "Live Music Gig", "category": "music-events", "budget": "budget_high", "group_size": "size_large",
     "indoor_outdoor": "indoor", "best_days": ["fri", "sat"], "best_times": ["evening"]},
    {"name": "Karaoke Night", "category": "music-events", "budget": "budget_medium", "group_size": "size_medium",
     "indoor_outdoor": "indoor", "best_days": ["fri", "sat"], "best_times": ["evening"]},
    {"name": "Concert in the Park", "category": "music-events", "budget": "budget_low", "group_size": "size_large",
     "indoor_outdoor": "outdoor", "best_days": ["sun"], "best_times": ["afternoon"]},
    {"name": "Road Trip", "category": "travel-road-trips", "budget": "budget_high", "group_size": "size_medium",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "City Day Tour", "category": "travel-road-trips", "budget": "budget_medium", "group_size": "size_medium",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "Weekend Getaway", "category": "travel-road-trips", "budget": "budget_high", "group_size": "size_small",
     "indoor_outdoor": "outdoor", "best_days": WEEKEND, "best_times": ["morning"]},
    {"name": "Beach Cleanup", "category": "volunteering", "budget": "budget_low", "group_size": "size_large",
     "indoor_outdoor": "outdoor", "best_days": ["sat"], "best_times": ["morning"]},
    {"name": "Community Food Drive", "category": "volunteering", "budget": "budget_low", "group_size": "size_large",
     "indoor_outdoor": "indoor", "best_days": ["sun"], "best_times": ["morning"]},
    {"name": "Tutoring Kids", "category": "volunteering", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": WEEKEND, "best_times": ["afternoon"]},
    {"name": "Casual Catch-up", "category": "other", "budget": "budget_low", "group_size": "size_small",
     "indoor_outdoor": "indoor", "best_days": MON_TO_SUN, "best_times": ["evening"]},
]

ACTIVITY_NAMES = tuple(activity["name"] for activity in ACTIVITY_TYPES)
