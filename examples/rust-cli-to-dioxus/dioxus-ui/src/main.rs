use dioxus::prelude::*;

#[cfg(feature = "web")]
fn main() {
    dioxus::launch(|| rsx! { Quote { initial_quantity: 1 } });
}

#[cfg(all(feature = "ssr", not(feature = "web")))]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let quantity: u32 = std::env::args()
        .nth(1)
        .ok_or("quantity required")?
        .parse()?;
    println!(
        "{}",
        dioxus::ssr::render_element(rsx! { Quote { initial_quantity: quantity } })
    );
    Ok(())
}

#[component]
fn Quote(initial_quantity: u32) -> Element {
    let mut input = use_signal(|| initial_quantity.to_string());
    let quote = input().parse::<u32>().map(legacy_quote::quote_cents);

    rsx! {
        main {
            label { r#for: "quantity", "Quantity" }
            input {
                id: "quantity",
                inputmode: "numeric",
                value: input(),
                oninput: move |event| input.set(event.value()),
            }
            match quote {
                Ok(cents) => rsx! { output { "{cents}" } },
                Err(_) => rsx! { p { "Enter a whole quantity from 0 to 4294967295." } },
            }
        }
    }
}
