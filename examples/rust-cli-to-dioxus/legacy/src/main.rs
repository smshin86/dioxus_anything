fn main() -> Result<(), Box<dyn std::error::Error>> {
    let quantity: u32 = std::env::args()
        .nth(1)
        .ok_or("quantity required")?
        .parse()?;
    println!("{}", legacy_quote::quote_cents(quantity));
    Ok(())
}
