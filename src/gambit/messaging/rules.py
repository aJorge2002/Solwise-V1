"""Who may be contacted and when (owner decisions, 2026-11-22). Pure functions."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

QUIET_START, QUIET_END = 8, 21   # sends allowed from 08:00 until 21:00 in the customer's time zone


def can_send(*, channel: str, consent_status: str, is_reply: bool, undeliverable: bool, channel_ready: bool) -> str | None:
    """None when the send is allowed, else the reason (shown to the person)."""
    if not channel_ready:
        return "texting not approved yet" if channel == "sms" else "email domain not verified"
    if consent_status == "opted_out":
        return "opted out"
    if undeliverable:
        return "undeliverable"
    if channel == "sms" and not is_reply and consent_status != "opted_in":
        return "not opted in for texts"
    return None


def next_allowed(now_utc: datetime, tz: str, start: int = QUIET_START, end: int = QUIET_END) -> datetime:
    """The first moment at or after ``now_utc`` (naive UTC) inside the allowed hours in ``tz``, as naive UTC."""
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("America/Los_Angeles")
    local = now_utc.replace(tzinfo=UTC).astimezone(zone)
    if start <= local.hour < end:
        return now_utc
    day = local.date() if local.hour < start else local.date() + timedelta(days=1)
    opening = datetime.combine(day, time(start), tzinfo=zone)
    return opening.astimezone(UTC).replace(tzinfo=None)


def utc_naive(text: str) -> datetime:
    moment = datetime.fromisoformat(text)
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo else moment


def stamp(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def one_line(text: str | None) -> str:
    """A subject or header value with any carriage return or line feed turned into a space (phase 2)."""
    return " ".join(part.strip() for part in (text or "").splitlines() if part.strip())


# Phase 2: quiet hours follow the customer's own area code when this short built-in table knows it; any other number
# (or none) uses the client's time zone. Area codes that span two zones are left out on purpose.
_ZONE_CODES = {
    "America/Los_Angeles": "209 213 279 310 323 341 350 408 415 424 442 510 530 559 562 619 626 628 650 657 661 669 707 "
                           "714 747 760 805 818 820 831 840 858 909 916 925 949 951 206 253 360 425 509 564 458 503 541 "
                           "971 702 725 775",
    "America/Denver": "303 719 720 970 983 385 435 801 505 575 406 307 208 986 915",
    "America/Phoenix": "480 520 602 623 928",
    "America/Chicago": "210 214 254 281 325 346 361 409 430 432 469 512 682 713 726 737 806 817 830 832 903 936 940 945 "
                       "956 972 979 217 224 309 312 331 447 464 618 630 708 773 779 815 847 872 218 320 507 612 651 763 "
                       "952 262 274 414 534 608 715 920 319 515 563 641 712 314 417 557 573 636 660 816 479 501 870 225 "
                       "318 337 504 985 228 601 662 769 205 251 256 334 659 938 405 539 572 580 918 316 620 785 913 308 "
                       "402 531 701 605 615 629 731 901 931 219 270 364",
    "America/New_York": "212 315 332 347 516 518 585 607 631 646 680 716 718 838 845 914 917 929 934 201 551 609 640 732 "
                        "848 856 862 908 973 215 223 267 272 412 445 484 570 582 610 717 724 814 835 878 239 305 321 352 "
                        "386 407 448 561 645 656 689 727 728 754 772 786 813 863 904 941 954 229 404 470 478 678 706 762 "
                        "770 912 943 252 336 472 704 743 828 910 919 980 984 803 839 843 854 864 276 434 540 571 703 757 "
                        "804 826 948 227 240 301 410 443 667 202 771 302 339 351 413 508 617 774 781 857 978 203 475 860 "
                        "959 401 603 802 207 216 220 234 283 326 330 380 419 436 440 513 567 614 740 937 231 248 269 313 "
                        "517 586 616 734 810 947 989 260 317 463 574 765 930 502 606 859 304 681 423 865",
    "America/Anchorage": "907",
    "Pacific/Honolulu": "808",
}
AREA_ZONES = {code: zone for zone, codes in _ZONE_CODES.items() for code in codes.split()}


def zone_for(phone: str | None, fallback: str) -> str:
    """The time zone for a US number (+1 and its area code) when known, else ``fallback`` (the client's zone)."""
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    if len(digits) == 11 and digits[0] == "1":
        return AREA_ZONES.get(digits[1:4], fallback)
    if len(digits) == 10:
        return AREA_ZONES.get(digits[:3], fallback)
    return fallback
