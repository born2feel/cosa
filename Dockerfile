FROM rust:1-slim-bookworm AS builder
WORKDIR /build
COPY Cargo.lock Cargo.toml ./
COPY memory ./memory
COPY native ./native
RUN cargo build --locked -j 2 --profile staging --workspace

FROM debian:bookworm-slim
COPY --from=builder /build/target/staging/cosa /usr/local/bin/cosa
COPY --from=builder /build/target/staging/cosa-memory /usr/local/bin/cosa-memory
USER 65532:65532
CMD ["cosa", "serve"]
