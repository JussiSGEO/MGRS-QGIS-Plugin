# World Magnetic Model: magnetic declination for a place and a date.
#
# The coefficients below are the official WMM-2025 set, released 11/13/2024 by the
# US National Centers for Environmental Information and the British Geological
# Survey. The model is valid from 2025.0 to 2030.0. After that, replace the table
# with the coefficients of the next model and update the three constants.

import datetime
import math

WMM_NAME = "WMM2025"
WMM_EPOCH = 2025.0
WMM_VALID_UNTIL = 2030.0

# degree n, order m, g, h (nanotesla), and their yearly change (nanotesla per year)
COEFFICIENTS = [
    (1, 0, -29351.8, 0.0, 12.0, 0.0),
    (1, 1, -1410.8, 4545.4, 9.7, -21.5),
    (2, 0, -2556.6, 0.0, -11.6, 0.0),
    (2, 1, 2951.1, -3133.6, -5.2, -27.7),
    (2, 2, 1649.3, -815.1, -8.0, -12.1),
    (3, 0, 1361.0, 0.0, -1.3, 0.0),
    (3, 1, -2404.1, -56.6, -4.2, 4.0),
    (3, 2, 1243.8, 237.5, 0.4, -0.3),
    (3, 3, 453.6, -549.5, -15.6, -4.1),
    (4, 0, 895.0, 0.0, -1.6, 0.0),
    (4, 1, 799.5, 278.6, -2.4, -1.1),
    (4, 2, 55.7, -133.9, -6.0, 4.1),
    (4, 3, -281.1, 212.0, 5.6, 1.6),
    (4, 4, 12.1, -375.6, -7.0, -4.4),
    (5, 0, -233.2, 0.0, 0.6, 0.0),
    (5, 1, 368.9, 45.4, 1.4, -0.5),
    (5, 2, 187.2, 220.2, 0.0, 2.2),
    (5, 3, -138.7, -122.9, 0.6, 0.4),
    (5, 4, -142.0, 43.0, 2.2, 1.7),
    (5, 5, 20.9, 106.1, 0.9, 1.9),
    (6, 0, 64.4, 0.0, -0.2, 0.0),
    (6, 1, 63.8, -18.4, -0.4, 0.3),
    (6, 2, 76.9, 16.8, 0.9, -1.6),
    (6, 3, -115.7, 48.8, 1.2, -0.4),
    (6, 4, -40.9, -59.8, -0.9, 0.9),
    (6, 5, 14.9, 10.9, 0.3, 0.7),
    (6, 6, -60.7, 72.7, 0.9, 0.9),
    (7, 0, 79.5, 0.0, -0.0, 0.0),
    (7, 1, -77.0, -48.9, -0.1, 0.6),
    (7, 2, -8.8, -14.4, -0.1, 0.5),
    (7, 3, 59.3, -1.0, 0.5, -0.8),
    (7, 4, 15.8, 23.4, -0.1, 0.0),
    (7, 5, 2.5, -7.4, -0.8, -1.0),
    (7, 6, -11.1, -25.1, -0.8, 0.6),
    (7, 7, 14.2, -2.3, 0.8, -0.2),
    (8, 0, 23.2, 0.0, -0.1, 0.0),
    (8, 1, 10.8, 7.1, 0.2, -0.2),
    (8, 2, -17.5, -12.6, 0.0, 0.5),
    (8, 3, 2.0, 11.4, 0.5, -0.4),
    (8, 4, -21.7, -9.7, -0.1, 0.4),
    (8, 5, 16.9, 12.7, 0.3, -0.5),
    (8, 6, 15.0, 0.7, 0.2, -0.6),
    (8, 7, -16.8, -5.2, -0.0, 0.3),
    (8, 8, 0.9, 3.9, 0.2, 0.2),
    (9, 0, 4.6, 0.0, -0.0, 0.0),
    (9, 1, 7.8, -24.8, -0.1, -0.3),
    (9, 2, 3.0, 12.2, 0.1, 0.3),
    (9, 3, -0.2, 8.3, 0.3, -0.3),
    (9, 4, -2.5, -3.3, -0.3, 0.3),
    (9, 5, -13.1, -5.2, 0.0, 0.2),
    (9, 6, 2.4, 7.2, 0.3, -0.1),
    (9, 7, 8.6, -0.6, -0.1, -0.2),
    (9, 8, -8.7, 0.8, 0.1, 0.4),
    (9, 9, -12.9, 10.0, -0.1, 0.1),
    (10, 0, -1.3, 0.0, 0.1, 0.0),
    (10, 1, -6.4, 3.3, 0.0, 0.0),
    (10, 2, 0.2, 0.0, 0.1, -0.0),
    (10, 3, 2.0, 2.4, 0.1, -0.2),
    (10, 4, -1.0, 5.3, -0.0, 0.1),
    (10, 5, -0.6, -9.1, -0.3, -0.1),
    (10, 6, -0.9, 0.4, 0.0, 0.1),
    (10, 7, 1.5, -4.2, -0.1, 0.0),
    (10, 8, 0.9, -3.8, -0.1, -0.1),
    (10, 9, -2.7, 0.9, -0.0, 0.2),
    (10, 10, -3.9, -9.1, -0.0, -0.0),
    (11, 0, 2.9, 0.0, 0.0, 0.0),
    (11, 1, -1.5, 0.0, -0.0, -0.0),
    (11, 2, -2.5, 2.9, 0.0, 0.1),
    (11, 3, 2.4, -0.6, 0.0, -0.0),
    (11, 4, -0.6, 0.2, 0.0, 0.1),
    (11, 5, -0.1, 0.5, -0.1, -0.0),
    (11, 6, -0.6, -0.3, 0.0, -0.0),
    (11, 7, -0.1, -1.2, -0.0, 0.1),
    (11, 8, 1.1, -1.7, -0.1, -0.0),
    (11, 9, -1.0, -2.9, -0.1, 0.0),
    (11, 10, -0.2, -1.8, -0.1, 0.0),
    (11, 11, 2.6, -2.3, -0.1, 0.0),
    (12, 0, -2.0, 0.0, 0.0, 0.0),
    (12, 1, -0.2, -1.3, 0.0, -0.0),
    (12, 2, 0.3, 0.7, -0.0, 0.0),
    (12, 3, 1.2, 1.0, -0.0, -0.1),
    (12, 4, -1.3, -1.4, -0.0, 0.1),
    (12, 5, 0.6, -0.0, -0.0, -0.0),
    (12, 6, 0.6, 0.6, 0.1, -0.0),
    (12, 7, 0.5, -0.1, -0.0, -0.0),
    (12, 8, -0.1, 0.8, 0.0, 0.0),
    (12, 9, -0.4, 0.1, 0.0, -0.0),
    (12, 10, -0.2, -1.0, -0.1, -0.0),
    (12, 11, -1.3, 0.1, -0.0, 0.0),
    (12, 12, -0.7, 0.2, -0.1, -0.1),
]

EARTH_A = 6378.137              # WGS 84 semi-major axis, km
EARTH_F = 1 / 298.257223563     # WGS 84 flattening
MAGNETIC_RADIUS = 6371.2        # reference radius of the model, km


def decimal_year(date=None):
    # 1 July 2026 becomes about 2026.5; today is used when no date is given
    if date is None:
        date = datetime.date.today()
    start = datetime.date(date.year, 1, 1)
    days = (datetime.date(date.year + 1, 1, 1) - start).days
    return date.year + (date - start).days / float(days)


def declination(lat, lon, year, height_km=0.0):
    # magnetic declination in degrees, positive when magnetic north is east of true north
    phi = math.radians(lat)
    lam = math.radians(lon)

    # from geodetic latitude and height to geocentric radius and latitude
    e2 = EARTH_F * (2 - EARTH_F)
    rc = EARTH_A / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    p = (rc + height_km) * math.cos(phi)
    z = (rc * (1 - e2) + height_km) * math.sin(phi)
    r = math.sqrt(p * p + z * z)
    phi_c = math.asin(z / r)
    ct = math.sin(phi_c)        # cosine of the colatitude
    st = math.cos(phi_c)        # sine of the colatitude

    # Schmidt semi-normalised Legendre functions P[n][m] and their derivatives dP[n][m]
    size = 13
    P = [[0.0] * (size + 1) for i in range(size + 1)]
    dP = [[0.0] * (size + 1) for i in range(size + 1)]
    P[0][0] = 1.0
    for n in range(1, size):
        if n == 1:
            P[1][1] = st
            dP[1][1] = ct
        else:
            k = math.sqrt((2 * n - 1) / (2.0 * n))
            P[n][n] = k * st * P[n - 1][n - 1]
            dP[n][n] = k * (st * dP[n - 1][n - 1] + ct * P[n - 1][n - 1])
        for m in range(n):
            a = math.sqrt(n * n - m * m)
            b = math.sqrt((n - 1) ** 2 - m * m) if n - 2 >= m else 0.0
            before = P[n - 2][m] if n >= 2 else 0.0
            d_before = dP[n - 2][m] if n >= 2 else 0.0
            P[n][m] = ((2 * n - 1) * ct * P[n - 1][m] - b * before) / a
            dP[n][m] = ((2 * n - 1) * (ct * dP[n - 1][m] - st * P[n - 1][m]) - b * d_before) / a

    # add up the field: north and east components, and the downward one, in the geocentric frame
    dt = year - WMM_EPOCH
    north_c = 0.0
    east = 0.0
    down_c = 0.0
    for n, m, g, h, g_dot, h_dot in COEFFICIENTS:
        g = g + dt * g_dot
        h = h + dt * h_dot
        ratio = (MAGNETIC_RADIUS / r) ** (n + 2)
        cos_m = math.cos(m * lam)
        sin_m = math.sin(m * lam)
        north_c += ratio * (g * cos_m + h * sin_m) * dP[n][m]
        east += ratio * m * (g * sin_m - h * cos_m) * P[n][m] / st
        down_c -= (n + 1) * ratio * (g * cos_m + h * sin_m) * P[n][m]

    # turn from the geocentric to the geodetic frame; east is the same in both
    psi = phi_c - phi
    north = north_c * math.cos(psi) - down_c * math.sin(psi)
    return math.degrees(math.atan2(east, north))
