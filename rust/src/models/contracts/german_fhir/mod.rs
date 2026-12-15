//! German FHIR identifier check digits.

#[cfg(feature = "python")]
pub(crate) mod python;

/// Validate the ten-character invariant part of a statutory-insurance identifier.
pub fn is_valid_kvnr(value: &str) -> bool {
    let bytes = value.as_bytes();
    let [letter, digits @ .., check] = bytes else {
        return false;
    };
    if digits.len() != 8
        || !letter.is_ascii_uppercase()
        || !digits.iter().all(u8::is_ascii_digit)
        || !check.is_ascii_digit()
    {
        return false;
    }

    let alphabet_position = letter - b'A' + 1;
    let sum: u8 = [alphabet_position / 10, alphabet_position % 10]
        .into_iter()
        .chain(digits.iter().map(|digit| digit - b'0'))
        .enumerate()
        .map(|(index, digit)| {
            let product = digit * if index % 2 == 0 { 1 } else { 2 };
            product / 10 + product % 10
        })
        .sum();
    sum % 10 == check - b'0'
}

/// Validate an eight-digit IFA pharmaceutical product number.
pub fn is_valid_pzn(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.len() != 8 || !bytes.iter().all(u8::is_ascii_digit) {
        return false;
    }
    let (body, check) = bytes.split_at(7);
    let sum: u16 = body
        .iter()
        .enumerate()
        .map(|(index, digit)| u16::from(digit - b'0') * (index as u16 + 1))
        .sum();
    sum % 11 == u16::from(check[0] - b'0')
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn statutory_insurance_check_digit_uses_the_full_alphabet_position() {
        for value in ["X110411319", "A000000002", "Z000000005"] {
            assert!(is_valid_kvnr(value));
        }
        for value in [
            "X110411318",
            "x110411319",
            "A00000000２",
            "",
            "A000000002\n",
        ] {
            assert!(!is_valid_kvnr(value));
        }
    }

    #[test]
    fn pharmaceutical_check_digit_rejects_a_remainder_of_ten() {
        for value in ["04351736", "12345678"] {
            assert!(is_valid_pzn(value));
        }
        for value in ["04351737", "00002000", "0435173６", "1234567"] {
            assert!(!is_valid_pzn(value));
        }
    }
}
