"""Constants for the Victron VE.Bus integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "victron_vebus"
MANUFACTURER: Final = "Victron Energy"
DEFAULT_NAME: Final = "Victron VE.Bus"

CONF_ENABLE_CONTROLS: Final = "enable_controls"
# How the integration may be used, chosen when it is added or reconfigured.
CONF_USAGE: Final = "usage"
USAGE_MONITOR: Final = "monitor"
USAGE_CONTROL: Final = "monitor_and_control"
CONF_ACKNOWLEDGE: Final = "acknowledge"
# Battery Operational Limits: once sent, the Multi stops charging and inverting
# if they are not refreshed within 5 minutes, until it is restarted.
CONF_ENABLE_BATTERY_LIMITS: Final = "enable_battery_limits"
CONF_ENABLE_ESS_CONTROL: Final = "enable_ess_control"
CONF_SCAN_INTERVAL: Final = "scan_interval"
# Show active alarms (overload, low battery, temperature) as repair issues.
CONF_ALARM_ISSUES: Final = "alarm_issues"

DEFAULT_SCAN_INTERVAL: Final = 2
MIN_SCAN_INTERVAL: Final = 1
MAX_SCAN_INTERVAL: Final = 30

# The VE.Bus address of the system's master (the L1 phase master).
DEFAULT_ADDRESS: Final = 0

# The ESS setpoint is written again at least this often (seconds) while
# external control is on; the assistant falls back without updates.
ESS_REFRESH_INTERVAL: Final = 10
ESS_SETPOINT_LIMIT: Final = 30000
# What is written when external control stops (turned off, unload, Home
# Assistant stopping). Never 0 W: in ESS mode 3 that makes the battery carry
# the whole load, with no minimum SoC. "hold" writes the hold setpoint (the
# grid carries the AC output loads, plus a margin for the Multi's own
# consumption); "none" writes nothing and lets the setpoint expire into the
# assistant's own fallback. To be decided by hardware test H1
# (docs/ess-controller.md §9.4).
ESS_RELEASE_HOLD: Final = "hold"
ESS_RELEASE_NONE: Final = "none"
ESS_HOLD_MARGIN: Final = 50
# The automatic ESS refresh can be paused for the controller's self-test, at
# most this long (seconds); it then resumes by itself.
ESS_MAX_REFRESH_PAUSE: Final = 900

# Fired on the event bus when the MK3 link was re-established or the device
# restarted (boot frames). ESS external control is turned off then.
EVENT_VEBUS_RESET: Final = "victron_vebus_reset"
RESET_RECONNECTED: Final = "reconnected"
RESET_DEVICE_RESTARTED: Final = "device_restarted"

# Raise a repair issue when the device has been unreachable for this long.
UNAVAILABLE_ISSUE_DELAY: Final = 300
# Link quality: share of answered requests over this window (seconds). A
# repair issue is raised below the first rate (with enough requests to be
# sure) and removed again above the second.
LINK_QUALITY_WINDOW: Final = 300
LINK_ISSUE_MIN_REQUESTS: Final = 100
LINK_ISSUE_BELOW: Final = 90.0
LINK_ISSUE_CLEAR: Final = 95.0
# "Allow critical changes" turns itself off again after this many seconds.
CRITICAL_UNLOCK_DURATION: Final = 600
# Power samples further apart than this (or 5 polling intervals, if longer)
# are not integrated into the energy sensors.
ENERGY_MIN_GAP: Final = 60

# Time allowed for probing the interface and initialising the device.
PROBE_TIMEOUT: Final = 15
SETUP_TIMEOUT: Final = 30

SERVICE_SET_REMOTE_PANEL_STATE: Final = "set_remote_panel_state"
SERVICE_SET_MODE: Final = "set_mode"
SERVICE_SET_SETTING: Final = "set_setting"
SERVICE_SET_FEATURE: Final = "set_feature"
SERVICE_EQUALISE: Final = "equalise"
SERVICE_RESTART: Final = "restart"
SERVICE_SAVE_SETTINGS: Final = "save_settings"
ATTR_MODE: Final = "mode"
ATTR_CURRENT_LIMIT: Final = "current_limit"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_ACKNOWLEDGE_RISK: Final = "acknowledge_risk"
ATTR_SETTING: Final = "setting"
ATTR_VALUE: Final = "value"
ATTR_FEATURE: Final = "feature"
ATTR_ENABLED: Final = "enabled"
ATTR_PERSISTENT: Final = "persistent"

# Sent when setting ranges read after start-up allow more entities.
SIGNAL_RANGES: Final = "victron_vebus_ranges_{}"
# Missing setting ranges are read again after this many seconds, then at
# RANGES_RETRY_INTERVAL.
RANGES_FIRST_RETRY: Final = 60
RANGES_RETRY_INTERVAL: Final = 300
# Battery limits not sent for this long raise a repair issue (the Multi
# stops charging and inverting after 5 minutes without them).
BATTERY_LIMITS_STALE: Final = 120

# Peak shaving on price, phase 0: a plan shown as advice, nothing is
# controlled (docs/peak-shaving.md). Optional: off unless enabled, and then
# it needs the price entity, the state of charge entity, the capacity and the
# battery cost.
CONF_PS_ENABLED: Final = "ps_enabled"
CONF_PS_PRICE_ENTITY: Final = "ps_price_entity"
CONF_PS_SOC_ENTITY: Final = "ps_soc_entity"
CONF_PS_PRICE_MULTIPLIER: Final = "ps_price_multiplier"
CONF_PS_PRICE_ADDER: Final = "ps_price_adder"
CONF_PS_CAPACITY: Final = "ps_battery_capacity"
CONF_PS_BATTERY_COST: Final = "ps_battery_cost"
CONF_PS_EFFICIENCY: Final = "ps_efficiency"
CONF_PS_MIN_SOC: Final = "ps_min_soc"
CONF_PS_CHARGE_MAX_SOC: Final = "ps_charge_max_soc"
CONF_PS_ALLOW_GRID_CHARGE: Final = "ps_allow_grid_charge"
CONF_PS_MAX_GRID_CHARGE: Final = "ps_max_grid_charge"
# Another battery on the same grid connection (the house's). Optional rule,
# off unless turned on:
# the Multi's battery is not charged from the grid while that one discharges,
# unless it has to be (below the minimum state of charge).
CONF_PS_HOUSE_BATTERY_BLOCK: Final = "ps_house_battery_block"
CONF_PS_HOUSE_BATTERY_ENTITY: Final = "ps_house_battery_entity"
CONF_PS_HOUSE_BATTERY_DISCHARGING: Final = "ps_house_battery_discharging"
# The sun: a solar forecast integration (a config entry id, or PS_SOLAR_NONE)
# and the solar charger's power sensor, both optional.
CONF_PS_SOLAR_FORECAST: Final = "ps_solar_forecast"
CONF_PS_SOLAR_POWER_ENTITY: Final = "ps_solar_power_entity"
PS_SOLAR_NONE: Final = "none"
PS_POSITIVE: Final = "positive"
PS_NEGATIVE: Final = "negative"
PS_OPTION_PREFIX: Final = "ps_"

DEFAULT_PS_EFFICIENCY: Final = 75
DEFAULT_PS_MIN_SOC: Final = 20
DEFAULT_PS_CHARGE_MAX_SOC: Final = 95
DEFAULT_PS_MAX_GRID_CHARGE: Final = 500
# The other battery counts as discharging above this power (W).
PS_HOUSE_BATTERY_THRESHOLD: Final = 50
# The load forecast is the average per hour of the day over this many days.
PS_LOAD_HISTORY_DAYS: Final = 14
# The solar charger's power per hour of the day is averaged over this many
# days: short, because the sun's hours move with the season.
PS_SOLAR_HISTORY_DAYS: Final = 7
# Integrations whose solar forecast names each period by its end. Others are
# read as naming it by its start.
PS_SOLAR_KEYED_BY_END: Final = frozenset({"forecast_solar"})
# The plan is made again when the state of charge has moved this far (%).
PS_REPLAN_SOC_CHANGE: Final = 2.0
