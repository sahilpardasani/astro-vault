import pytest
from astrology_math import (
    count_houses, 
    get_mandook_hora_sign, 
    calculate_arudha_lagna, 
    calculate_upapada_lagna,
    calculate_part_of_fortune
)

class TestAstrologyMath:

    def test_count_houses_standard(self):
        assert count_houses(1, 5) == 5   
        assert count_houses(4, 3) == 6   

    def test_count_houses_wrap_around(self):
        assert count_houses(10, 4) == 1  
        assert count_houses(12, 2) == 1  
        assert count_houses(11, 12) == 10 

    def test_mandook_hora(self):
        assert get_mandook_hora_sign(1, 14.5) == 1
        assert get_mandook_hora_sign(7, 5.0) == 7
        assert get_mandook_hora_sign(1, 15.0) == 11  
        assert get_mandook_hora_sign(4, 25.5) == 2   

    def test_arudha_lagna_standard(self):
        assert calculate_arudha_lagna(1, 2) == 3
        assert calculate_arudha_lagna(4, 6) == 8

    def test_arudha_lagna_exceptions(self):
        assert calculate_arudha_lagna(1, 1) == 10
        assert calculate_arudha_lagna(1, 4) == 4
        assert calculate_arudha_lagna(1, 7) == 10

    def test_upapada_lagna(self):
        assert calculate_upapada_lagna(2, 6) == 11
        assert calculate_upapada_lagna(2, 1) == 10
        
    def test_part_of_fortune(self):
        # Case 1: Day Birth. Asc = 0 (Aries), Moon = 90 (Cancer), Sun = 270 (Capricorn - 10th House)
        # Distance Sun to Asc = 270 >= 180 (Day Birth)
        # PoF = (0 + 90 - 270) % 360 = 180
        pof, birth_type = calculate_part_of_fortune(0, 90, 270)
        assert pof == 180
        assert birth_type == "Day Birth"
        
        # Case 2: Night Birth. Asc = 0 (Aries), Moon = 90 (Cancer), Sun = 90 (Cancer - 4th House)
        # Distance Sun to Asc = 90 < 180 (Night Birth)
        # PoF = (0 + 90 - 90) % 360 = 0
        pof, birth_type = calculate_part_of_fortune(0, 90, 90)
        assert pof == 0
        assert birth_type == "Night Birth"