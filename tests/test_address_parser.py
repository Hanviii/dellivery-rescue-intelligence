from backend.conversation.address_parser import extract_address


def test_extracts_house_landmark_pincode_and_existing_ndr_city():
    fields = extract_address(
        "The address is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
        {"address": {"city": "Bengaluru"}},
    )
    assert fields == {
        "line1": "Flat 302, Shanti Apartments, Sector 21",
        "landmark": "SBI ATM",
        "city": "Bengaluru",
        "pincode": "560038",
    }


def test_explicit_city_overrides_ndr_city():
    fields = extract_address("12 Main Road, near City Mall, city: Mysuru, pincode 570001",
                             {"address": {"city": "Bengaluru"}})
    assert fields["city"] == "Mysuru"
    assert fields["landmark"] == "City Mall"
    assert fields["pincode"] == "570001"
