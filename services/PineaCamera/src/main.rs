fn main() -> std::io::Result<()> {
    pinea_devices::serve(pinea_devices::Role::Camera)
}
