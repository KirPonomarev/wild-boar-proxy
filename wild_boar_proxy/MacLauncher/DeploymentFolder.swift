// SPDX-FileCopyrightText: 2026 Kirill Ponomarev
// SPDX-License-Identifier: AGPL-3.0-or-later
import AppKit

// The selection is never a new deployment, a bookmark or a credential.
// This is offered only after the controller has validated its data root.
// Read just the configured location and compare filesystem metadata. Only
// the controller can read the binding, check the account and approve a build.
struct DeploymentFolder: Equatable {
    let url: URL
    private let config: URL
    private let volume: URL?
    private let rootID: ino_t
    private let bindingID, settingsID: FileStamp
    private let device: dev_t
    private struct Header: Decodable { let data_root: String }
    private struct FileStamp: Equatable {
        let inode: ino_t, bytes: off_t, seconds: Int, nanoseconds: Int
        init(_ file: stat) {
            inode = file.st_ino
            bytes = file.st_size
            seconds = file.st_mtimespec.tv_sec
            nanoseconds = file.st_mtimespec.tv_nsec
        }
    }

    static func read(config: URL, volume: URL? = nil) -> DeploymentFolder? {
        let fd = Darwin.open(config.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { return nil }
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? file.close() }
        var settings = stat()
        guard fstat(fd, &settings) == 0, privateFile(settings, 8192),
              let data = try? file.read(upToCount: 8193), data.count == settings.st_size,
              let path = (try? JSONDecoder().decode(Header.self, from: data))?.data_root,
              path.hasPrefix("/"), !path.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains)
        else { return nil }
        let url = URL(fileURLWithPath: path, isDirectory: true)
        let parts = url.pathComponents
        if let volume {
            guard path.hasPrefix(volume.path + "/"), parts.count >= volume.pathComponents.count + 2 else { return nil }
        } else {
            // Exclude the home directory, drive root and the entire Volumes folder.
            guard parts.count >= 5, parts[1] == "Volumes" else { return nil }
        }
        // Foundation can shorten a canonical macOS path to an alias. Require
        // the literal component chain to consist solely of real directories.
        var current = "", entry = stat()
        for component in parts.dropFirst() {
            current += "/" + component
            guard component != ".", component != "..", lstat(current, &entry) == 0,
                  entry.st_mode & S_IFMT == S_IFDIR else { return nil }
        }
        guard current == path, url.path == path else { return nil }
        var root = stat(), binding = stat()
        guard lstat(path, &root) == 0, root.st_mode & S_IFMT == S_IFDIR,
              root.st_uid == getuid(), root.st_mode & 0o077 == 0 else { return nil }
        for item in ["home", "profile", "managed"] {
            var entry = stat()
            guard lstat(path + "/" + item, &entry) == 0,
                  entry.st_mode & S_IFMT == S_IFDIR, entry.st_uid == getuid(),
                  entry.st_mode & 0o022 == 0, entry.st_dev == root.st_dev else { return nil }
        }
        guard lstat(path + "/workflow-companion.json", &binding) == 0,
              privateFile(binding, 2048), binding.st_dev == root.st_dev else { return nil }
        return DeploymentFolder(url: url, config: config, volume: volume, rootID: root.st_ino,
                                bindingID: FileStamp(binding), settingsID: FileStamp(settings), device: root.st_dev)
    }

    private static func privateFile(_ info: stat, _ limit: Int64) -> Bool {
        info.st_mode & S_IFMT == S_IFREG && info.st_uid == getuid() && info.st_nlink == 1
            && info.st_mode & 0o077 == 0 && info.st_size > 0 && info.st_size <= limit
    }
    func accepts(_ choice: URL) -> Bool {
        choice.isFileURL && (choice.host ?? "").isEmpty && choice.path == url.path
    }
    func matches(_ choice: URL) -> Bool {
        accepts(choice) && Self.read(config: config, volume: volume) == self
    }
}

final class DeploymentPicker: NSObject, NSOpenSavePanelDelegate {
    private let target: DeploymentFolder
    init(_ target: DeploymentFolder) { self.target = target }

    func panel(_ sender: Any, shouldEnable url: URL) -> Bool { target.accepts(url) }
    func panel(_ sender: Any, validate url: URL) throws {
        guard target.matches(url) else {
            throw NSError(domain: "WBP.Folder", code: 1, userInfo: [
                NSLocalizedDescriptionKey: "Подтвердите только исходную папку WBP. Выбрать другой профиль здесь нельзя."
            ])
        }
    }

    // Both results arrive on the main queue. A late filesystem reply
    // cannot show a sheet after the operator has moved on.
    private final class Pending {
        var waiting = true
        func claim() -> Bool { defer { waiting = false }; return waiting }
    }
    static func choose(in window: NSWindow, completion: @escaping (Bool?) -> Void) {
        let request = Pending()
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) {
            if request.claim() { completion(false) }
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let config = FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/Wild Boar Proxy/desktop.json")
            let target = DeploymentFolder.read(config: config)
            DispatchQueue.main.async {
                guard request.claim() else { return }
                guard let target else { completion(false); return }
                let delegate = DeploymentPicker(target)
                let panel = NSOpenPanel()
                panel.title = "Данные Wild Boar Proxy"
                panel.message = "Подтвердите папку «\(target.url.lastPathComponent)» для WBP. Повторится только проверка статуса."
                panel.prompt = "Подтвердить"
                panel.canChooseDirectories = true
                panel.canChooseFiles = false
                panel.allowsMultipleSelection = false
                panel.canCreateDirectories = false
                panel.resolvesAliases = false
                panel.directoryURL = target.url
                panel.delegate = delegate
                panel.beginSheetModal(for: window) { response in
                    defer { panel.delegate = nil }
                    guard response == .OK else { completion(nil); return }
                    completion(panel.urls.count == 1 && delegate.target.matches(panel.urls[0]))
                }
            }
        }
    }
}
