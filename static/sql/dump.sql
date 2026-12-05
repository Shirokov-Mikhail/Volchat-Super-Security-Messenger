-- VolChat schema-only SQL dump
-- Portable across MySQL 8+ and MariaDB 10.11+

SET SQL_MODE = "NO_AUTO_VALUE_ON_ZERO";
SET time_zone = "+00:00";
SET NAMES utf8mb4;

-- --------------------------------------------------------
-- Table structure for table `users`
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `users` (
    `id`          INT           NOT NULL AUTO_INCREMENT,
    `Login`       VARCHAR(100)  NOT NULL,
    `email`       VARCHAR(100)  DEFAULT NULL,
    `tel`         VARCHAR(100)  DEFAULT NULL,
    `password`    VARCHAR(300)  DEFAULT NULL,
    `private_key` MEDIUMTEXT    DEFAULT NULL,
    `public_key`  VARCHAR(2000) DEFAULT NULL,
    `iv`          VARCHAR(600)  DEFAULT NULL,
    PRIMARY KEY (`id`),
    UNIQUE KEY `uq_users_login` (`Login`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------
-- Table structure for table `chats`
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `chats` (
    `id`          INT          NOT NULL AUTO_INCREMENT,
    `name`        VARCHAR(100) NOT NULL,
    `type`        VARCHAR(30)  NOT NULL DEFAULT 'local',
    `description` VARCHAR(100) DEFAULT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_chats_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------
-- Table structure for table `chat_members`
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `chat_members` (
    `chat_id`      INT           NOT NULL,
    `user_id`      INT           NOT NULL,
    `role`         VARCHAR(100)  NOT NULL DEFAULT 'member',
    `joined_at`    TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `last_read_id` CHAR(36)      DEFAULT NULL,
    `sender_key`   VARCHAR(600)  DEFAULT NULL,
    `iv`           VARCHAR(2000) DEFAULT NULL,
    PRIMARY KEY (`chat_id`, `user_id`),
    KEY `idx_chat_members_user` (`user_id`),
    CONSTRAINT `fk_chat_members_chat`
        FOREIGN KEY (`chat_id`) REFERENCES `chats` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_chat_members_user`
        FOREIGN KEY (`user_id`) REFERENCES `users` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------
-- Table structure for table `messages`
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `messages` (
    `id`         INT           NOT NULL AUTO_INCREMENT,
    `chat_id`    INT           NOT NULL,
    `type`       VARCHAR(30)   NOT NULL DEFAULT 'text',
    `author_id`  INT           NOT NULL,
    `content`    TEXT          NOT NULL,
    `created_at` TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `parent_id`  INT           DEFAULT NULL,
    `iv`         VARCHAR(2000) NOT NULL DEFAULT '',
    PRIMARY KEY (`id`),
    KEY `idx_messages_chat_created` (`chat_id`, `created_at`),
    KEY `idx_messages_author` (`author_id`),
    KEY `idx_messages_parent` (`parent_id`),
    CONSTRAINT `fk_messages_chat`
        FOREIGN KEY (`chat_id`) REFERENCES `chats` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_messages_author`
        FOREIGN KEY (`author_id`) REFERENCES `users` (`id`) ON DELETE CASCADE,
    CONSTRAINT `fk_messages_parent`
        FOREIGN KEY (`parent_id`) REFERENCES `messages` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------
-- Table structure for table `refresh`
-- --------------------------------------------------------

CREATE TABLE IF NOT EXISTS `refresh` (
    `id`         VARCHAR(36) NOT NULL,
    `created_at` DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `max_age`    INT         NOT NULL,
    `expires_at` DATETIME    NOT NULL,
    PRIMARY KEY (`id`),
    KEY `idx_refresh_expires_at` (`expires_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
