"""Default install identity for a source checkout.

The release builder replaces this module in each payload with edition-specific
values so AI and Traditional plugins can be installed side by side.
"""

PLUGIN_ID = "spot6_cage_detection"
PROVIDER_ID = "spot6cage"
DATA_DIR_NAME = "SPOT6CageDetection"
MENU_NAME = "SPOT6 Cage Detection"
DISPLAY_NAME = "SPOT6 Cage Detection"
PARALLEL = False
