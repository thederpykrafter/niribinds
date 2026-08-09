# niribinds

>While the AUR is not excepting new users this will remain only here for now.

## Installation

> This is just a python script, you can also run it locally if you prefer

```sh
git clone https://github.com/thederpykrafter/niribinds.git
cd niribinds
makepkg -sci
```

## Usage

Use with a floating terminal (set in windowrules)
```kdl
// ~/.config/niri.kdl
binds {
    //...
    Mod+Shift+Slash hotkey-overlay-title="Show hotkey overlay" { spawn-sh "kitty -e niribinds" }
    //...
}
```
Or use `niribinds` in your current terminal session.

## Screenshots
- In a floating terminal

![Session Screenshot](assets/Screenshot-Session.png)
- Default view (Show `hotkey-overlay-title`)
![Window Screenshot](assets/Screenshot-Window.png)
- Secondary view (Show `command`)
![Alternate View Window Screenshot](assets/Screenshot-Window-Alt-Menu.png)
