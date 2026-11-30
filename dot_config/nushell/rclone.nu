# Shortcuts for the managed pvc remote. The remote configuration is exported by
# env.nu; these commands never start or manage the T9K forwarding process.
export def --wrapped pvc-pull [remote: string, ...arguments: string] {
    let has_destination = if ($arguments | is-empty) { false } else { (not ($arguments | first | str starts-with "-")) }
    let destination = if $has_destination { $arguments | first } else { "." }
    let flags = if $has_destination { $arguments | skip 1 } else { $arguments }
    let source = if ($remote | str starts-with "pvc:") { $remote } else { $"pvc:($remote)" }
    ^rclone copy ...$flags $source $destination
}

export def --wrapped pvc-push [local: string, remote: string, ...flags: string] {
    let destination = if ($remote | str starts-with "pvc:") { $remote } else { $"pvc:($remote)" }
    ^rclone copy ...$flags $local $destination
}

export def --wrapped pvc-ls [...arguments: string] {
    let has_path = if ($arguments | is-empty) { false } else { (not ($arguments | first | str starts-with "-")) }
    let path = if $has_path { $arguments | first } else { "/" }
    let flags = if $has_path { $arguments | skip 1 } else { $arguments }
    let source = if ($path | str starts-with "pvc:") { $path } else { $"pvc:($path)" }
    ^rclone lsd ...$flags $source
}
