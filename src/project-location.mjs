function text(value) {
  return typeof value === 'string' && value.trim().length > 0 ? value.trim() : null;
}

export function projectLocationBlocker(project) {
  const source = project && typeof project === 'object' ? project : {};
  const kind = typeof source.locationKind === 'string' ? source.locationKind : '';
  const sshHost = text(source.sshHost);
  const remoteHost = text(source.remoteHost);
  const metadataMissing = !Object.hasOwn(source, 'locationKind')
    || !Object.hasOwn(source, 'sshHost')
    || !Object.hasOwn(source, 'remoteHost');
  const metadataInvalid = (source.sshHost !== null && !sshHost) || (source.remoteHost !== null && !remoteHost);
  if (kind === 'remote' || remoteHost) {
    return `The current project is on a remote Octopus host${remoteHost ? ` "${remoteHost}"` : ''}. pstack Swarm will not request permissions or launch work for a nonlocal project because the current host launch path can report a false failure or duplicate the coordinator.`;
  }
  if (kind === 'ssh' || sshHost) {
    return `The current project is on SSH host${sshHost ? ` "${sshHost}"` : ''}. pstack Swarm will not request permissions or launch work for a nonlocal project because agents do not run through this local plugin launch path there.`;
  }
  if (!metadataMissing && !metadataInvalid && kind === 'local') return null;
  return `pstack Swarm is unable to verify that the current project is local from projects.current locationKind/sshHost/remoteHost metadata, so it will not request permissions or launch work.`;
}
