FROM rust:1.99-alpine AS build
RUN apk add --no-cache musl-dev
WORKDIR /src
COPY services/inference/Cargo.toml services/inference/Cargo.lock ./services/inference/
COPY services/inference/src ./services/inference/src
WORKDIR /src/services/inference
RUN cargo build --release --locked
FROM alpine:latest
COPY --from=build /src/services/inference/target/release/scopeatlas-inference /usr/local/bin/scopeatlas-inference
EXPOSE 8081
ENTRYPOINT ["scopeatlas-inference"]
