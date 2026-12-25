# Commerce Review on Maven Central

Planned release `io.github.vjyavatar:commerce-review:0.1.0` uses Java 21.
Packaging and configuring this workflow do not establish publication.

## Local verification

From the repository root, run the following without publishing credentials.

```sh
mvn -B -ntp -f spring-ai/pom.xml clean verify
ls -lh spring-ai/target/commerce-review-0.1.0*.jar
```

The primary JAR exposes ordinary class files for Maven consumers. The
`exec` classifier carries Spring Boot dependencies and the demonstration
MCP connections. The thin JAR excludes those connection settings. See the
[demo instructions](README.md) for the two local Python servers and fixtures.
Sources and Javadocs are attached by default.

## Release prerequisites

1. Confirm control of the `io.github.vjyavatar` namespace in the
   [Central Portal](https://central.sonatype.com/). Check that the target
   version has never been published.
2. Configure GitHub Actions repository secrets or authorized organization
   secrets. Use `CENTRAL_USERNAME` and `CENTRAL_PASSWORD` for the two parts
   of a Central Portal user token. Keep credentials out of workflow inputs.
3. Provide the ASCII-armored, passphrase-protected transferable OpenPGP
   secret signing key in `MAVEN_GPG_KEY` and its passphrase in
   `MAVEN_GPG_PASSPHRASE`. The Maven GPG plugin reads these through its
   BC signer. Ensure Central can retrieve the corresponding public key.

A push to main runs only a presence check reporting two booleans in the
Actions summary. It cannot verify credentials, key ownership or namespace
access. No release artifacts are built or uploaded by this workflow on push.

## Manual publication

Review the intended main commit and wait for its CI tests to pass. Select
**Actions → Maven Central → Run workflow** in `vjyavatar/batchproof`.
Choose `main` and enter `io.github.vjyavatar:commerce-review:0.1.0` exactly.
A mismatched confirmation skips publication. Missing secrets stop a manual run.

The release job checks coordinates, runs tests and inspects both JARs before
exposing publication credentials to the deployment step. The `central`
profile signs the POM and all attached artifacts. It uploads to Central,
publishes after validation and waits for the published state. Central
versions are immutable. If the workflow times out, check the Portal deployment
before retrying. Confirm the artifacts in the
[repository directory](https://repo.maven.apache.org/maven2/io/github/vjyavatar/commerce-review/0.1.0/).
For a future release, update the POM version, workflow confirmation,
package checks, launcher and documentation together.

## References

- [Central publishing requirements](https://central.sonatype.org/publish/requirements/)
- [Central Portal Maven plugin](https://central.sonatype.org/publish/publish-portal-maven/)
- [Maven GPG signer](https://maven.apache.org/plugins/maven-gpg-plugin/sign-mojo.html)
- [Spring Boot archive classifiers](https://docs.spring.io/spring-boot/maven-plugin/packaging.html)
