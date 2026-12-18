"""Fixed values the cloud expects, as the Comfort Cloud Android app sends them.

They come from the app itself. If Panasonic changes them in a new app version,
this is the only file to update.
"""

from typing import Final

# Panasonic ID, the sign-in every Panasonic app shares (an Auth0 tenant)
AUTH_BASE: Final = "https://authglb.digital.panasonic.com"
AUTH_AUTHORIZE: Final = f"{AUTH_BASE}/authorize"
AUTH_TOKEN: Final = f"{AUTH_BASE}/oauth/token"

# Comfort Cloud, which holds the heat pumps
CLOUD_BASE: Final = "https://accsmart.panasonic.com"
CLOUD_LOGIN: Final = f"{CLOUD_BASE}/auth/v2/login"
# Every Aquarea request goes through this one path,
# naming the real one in its body
CLOUD_TRANSFER_PATH: Final = "/remote/v1/app/common/transfer"
CLOUD_DEVICE_GROUPS_PATH: Final = "/device/group"

# The app's identity with Panasonic ID
APP_CLIENT_ID: Final = "Xmy6xIYIitMxngjB2rHvlm6HSDNnaMJx"
APP_REDIRECT_URI: Final = (
    "panasonic-iot-cfc://authglb.digital.panasonic.com"
    "/android/com.panasonic.ACCsmart/callback"
)
APP_SCOPE: Final = "openid offline_access comfortcloud.control a2w.control"
APP_AUDIENCE: Final = f"https://digital.panasonic.com/{APP_CLIENT_ID}/api/v1/"
# Base64 of {"name":"Auth0.Android","env":{"android":"30"},"version":"2.9.3"}
AUTH0_CLIENT: Final = (
    "eyJuYW1lIjoiQXV0aDAuQW5kcm9pZCIsImVudiI6eyJhbmRyb2lkIjoiMzAifSwi"
    "dmVyc2lvbiI6IjIuOS4zIn0="
)

# The app's identity with Comfort Cloud
APP_NAME: Final = "Comfort Cloud"
APP_TYPE: Final = "1"  # Android
# The cloud refuses versions it thinks too old (code 4106); newer ones are fine
APP_VERSION: Final = "5.1.2"
# Mixed into each request's x-cfc-api-key signature
APP_KEY: Final = "521325fb2dd486bf4831b47644317fca"

# What each part of the sign-in says it is
CLOUD_USER_AGENT: Final = "G-RAC"
AUTH_API_USER_AGENT: Final = "okhttp/4.10.0"
AUTH_BROWSER_USER_AGENT: Final = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/113.0.0.0 Mobile Safari/537.36"
)

# Answer codes from Comfort Cloud
CODE_TOKEN_EXPIRED: Final = 4100
CODE_APP_VERSION_TOO_OLD: Final = 4106
