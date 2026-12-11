FROM eclipse-temurin:21.0.11_10-jre-alpine@sha256:3f08b13888f595cc49edabea7250ba69499ba25602b267da591720769400e08c
WORKDIR /app
RUN addgroup -S -g 1001 auth && adduser -S -u 1001 -G auth auth
COPY --chown=1001:1001 target/oficina-auth.jar /app/oficina-auth.jar
USER 1001:1001
ENV AUTH_HTTP_BIND=0.0.0.0
ENV AUTH_HTTP_PORT=8080
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/oficina-auth.jar"]
