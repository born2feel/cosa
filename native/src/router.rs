use crate::Result;

#[derive(Debug, PartialEq)]
pub enum Route<'a> {
    Greet,
    Plugin(&'a str, &'a str),
    Audit(&'a str),
    Calculate(&'a str),
    Chat(&'a str),
    Workflow(&'a str),
    Recall(&'a str),
    Search(&'a str),
    Knowledge(&'a str),
    Review(&'a str),
    Security(&'a str),
    Monitor,
}
pub fn route(text: &str) -> Result<Route<'_>> {
    let s = text.trim();
    if s.is_empty() || s.chars().count() > 4096 {
        return Err("invalid message");
    }
    let (prefix, rest) = s.split_once(char::is_whitespace).unwrap_or((s, ""));
    let rest = rest.trim();
    let cmd = prefix.to_lowercase();
    if matches!(
        s.trim_end_matches(['!', '.']).to_lowercase().as_str(),
        "привет" | "здравствуй" | "hello"
    ) {
        return Ok(Route::Greet);
    }
    if s == "monitor:" {
        return Ok(Route::Monitor);
    }
    let tool = match cmd.as_str() {
        "calc:" | "/calc" | "посчитай" | "вычисли" => Route::Calculate(rest),
        "recall:" | "вспомни" => Route::Recall(rest),
        "search:" | "research:" => Route::Search(rest),
        "ask:" => Route::Knowledge(rest),
        "tool:" => {
            let (name, input) = rest
                .split_once(char::is_whitespace)
                .ok_or("missing plugin input")?;
            Route::Plugin(name, input.trim())
        }
        "audit:" => Route::Audit(rest),
        "review:" => Route::Review(rest),
        "security:" => Route::Security(rest),
        "n8n:" => Route::Workflow(rest),
        _ => {
            if s.chars()
                .all(|c| c.is_ascii_digit() || "+-*/×÷−() ".contains(c))
                && s.contains(['+', '*', '/', '×', '÷', '−', '-'])
            {
                return Ok(Route::Calculate(s));
            }
            if s.to_lowercase().contains("calculator") {
                let part = s
                    .trim_end_matches(['.', '?'])
                    .split(|c: char| !c.is_ascii_digit() && !"+-*/×÷−() ".contains(c))
                    .map(str::trim)
                    .filter(|x| {
                        x.contains(['+', '*', '/', '×', '÷', '−', '-'])
                            && x.chars().any(|c| c.is_ascii_digit())
                    })
                    .collect::<Vec<_>>();
                if let [expr] = part.as_slice() {
                    return Ok(Route::Calculate(expr));
                }
                return Err("use calc: expression");
            }
            return Ok(Route::Chat(s));
        }
    };
    if rest.is_empty() {
        return Err("empty tool input");
    }
    Ok(tool)
}

#[test]
fn dispatch() {
    assert_eq!(
        route("Вызови Calculator для 137 * 249. Ответь только числом."),
        Ok(Route::Calculate("137 * 249"))
    );
    assert_eq!(route("137 × 249"), Ok(Route::Calculate("137 × 249")));
    assert_eq!(route("Что такое Rust?"), Ok(Route::Chat("Что такое Rust?")));
    assert!(route("calc:").is_err());
    assert!(route(&"ю".repeat(4097)).is_err());
}
