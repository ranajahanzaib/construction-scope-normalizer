FROM golang:1.27-alpine AS build
WORKDIR /src
COPY services/api ./services/api
WORKDIR /src/services/api
RUN CGO_ENABLED=0 go build -o /out/scopeatlas ./cmd/scopeatlas
FROM scratch
COPY --from=build /out/scopeatlas /scopeatlas
EXPOSE 8080
ENTRYPOINT ["/scopeatlas"]
