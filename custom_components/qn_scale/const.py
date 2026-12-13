DOMAIN = "qn_scale"
LOCAL_NAME = "QN-Scale"

CONF_PROFILES = "profiles"  # options: {profile_id: name}
CONF_DETAILS = "details"  # options: {profile_id: {height_cm, birth_year, sex}}, all optional
CONF_AUTO_ASSIGN = "auto_assign"
CONF_TOLERANCE = "tolerance_kg"
DEFAULT_TOLERANCE = 2.0
CONF_DISPLAY_UNIT = "display_unit"  # what the scale's own display shows: "kg" or "lb"
DISPLAY_UNITS = ("kg", "lb")

EVENT_WEIGH_IN = "qn_scale_weigh_in"
ACTION_PREFIX = "QN_SCALE_ASSIGN_"  # mobile_app notification action: ACTION_PREFIX + profile_id
