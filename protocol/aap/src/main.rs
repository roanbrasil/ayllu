use std::io::{self, Read};
fn main() -> io::Result<()> {
    let mut bytes = Vec::new();
    io::stdin().take(16385).read_to_end(&mut bytes)?;
    if bytes.len() > 16384 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    if let Err(reason) = ayllu_aap::validate(&bytes) {
        eprintln!("{reason}");
        std::process::exit(1);
    }
    println!("Valid AAP 0.1 debate decision");
    Ok(())
}
