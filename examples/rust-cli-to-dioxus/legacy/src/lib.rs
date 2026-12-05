pub fn quote_cents(quantity: u32) -> u64 {
    let subtotal = u64::from(quantity) * 1_250;
    if quantity >= 10 {
        subtotal * 9 / 10
    } else {
        subtotal
    }
}
