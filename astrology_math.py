def count_houses(start_sign, count):
    """Moves forward by 'count' houses, inclusive of the start sign."""
    return ((start_sign - 1) + (count - 1)) % 12 + 1

def get_mandook_hora_sign(sign_num, degree):
    """Mandook Hora: If >= 15 degrees, jump 11 houses forward."""
    if degree >= 15:
        return count_houses(sign_num, 11)
    return sign_num

def calculate_arudha_lagna(lagna_sign, lagna_lord_pos):
    """
    AL Logic: Distance from Lagna to Lord. Count same distance from Lord.
    Exception: If result is in 1st or 7th house from Lagna, jump 10 houses.
    """
    dist = ((lagna_lord_pos - lagna_sign + 12) % 12) + 1
    pre_al = count_houses(lagna_lord_pos, dist)
    
    pre_al_house = ((pre_al - lagna_sign + 12) % 12) + 1
    if pre_al_house in [1, 7]:
        return count_houses(pre_al, 10)
    return pre_al

def calculate_upapada_lagna(lagna_sign, lord_12_pos):
    """
    UL Logic: Distance from 12th house to its Lord. Count same distance from Lord.
    Exception: If result is in 1st or 7th from the 12th house, jump 10 houses.
    """
    h12_sign = count_houses(lagna_sign, 12)
    dist_12 = ((lord_12_pos - h12_sign + 12) % 12) + 1
    pre_ul = count_houses(lord_12_pos, dist_12)
    
    pre_ul_house_from_12 = ((pre_ul - h12_sign + 12) % 12) + 1
    if pre_ul_house_from_12 in [1, 7]:
        return count_houses(pre_ul, 10)
    return pre_ul

def calculate_part_of_fortune(asc_deg, moon_deg, sun_deg):
    """
    Calculates the Part of Fortune (Pars Fortunae) based on Day/Night birth.
    Sun is above the horizon (Day Birth) if it's in houses 7-12 (distance from Ascendant is 180 to 360).
    Day Birth: Ascendant + Moon - Sun
    Night Birth: Ascendant + Sun - Moon
    """
    sun_dist_from_asc = (sun_deg - asc_deg) % 360
    is_day_birth = sun_dist_from_asc >= 180
    
    if is_day_birth:
        pof = (asc_deg + moon_deg - sun_deg) % 360
        birth_type = "Day Birth"
    else:
        pof = (asc_deg + sun_deg - moon_deg) % 360
        birth_type = "Night Birth"
        
    return pof, birth_type